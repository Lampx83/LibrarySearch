"""
Tra cứu bài báo khoa học từ nguồn mở bên ngoài (giống mục «Tra cứu bài báo» của AI Research).

Nguồn: OpenAlex, Crossref, arXiv, Europe PMC (không cần khoá); Semantic Scholar khi có SEMANTIC_SCHOLAR_API_KEY.
- Gọi song song, mỗi nguồn có thời hạn riêng; nguồn lỗi/chậm thì bỏ qua và báo trạng thái.
- Truy vấn tiếng Việt được chuyển sang từ khoá tiếng Anh bằng LLM nội bộ (LLM_BASE_URL); Crossref tìm thêm
  bằng nguyên văn tiếng Việt để không bỏ sót tạp chí trong nước.
- Gộp trùng theo DOI / nhan đề, xếp theo độ liên quan + trích dẫn + năm.
- Không gửi thông tin người dùng ra ngoài: chỉ gửi chính truy vấn tìm kiếm.
- OpenAlex tính 10 credit/lần tìm, hạn mức theo IP (dùng chung với dịch vụ khác trên máy chủ):
  dừng gọi khi số credit còn lại < OPENALEX_RESERVE; kết quả được lưu đệm 6 giờ.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, wait

UA = "NEU-Library-Search/1.1"
TIMEOUT = float(os.environ.get("EXTERNAL_TIMEOUT", "12"))
OPENALEX_KEY = os.environ.get("OPENALEX_API_KEY", "")
OPENALEX_RESERVE = int(os.environ.get("OPENALEX_RESERVE", "200"))
S2_KEY = os.environ.get("SEMANTIC_SCHOLAR_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "").rstrip("/")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen3.5-35b-a3b-int4")
try:
    LLM_HEADERS = json.loads(os.environ.get("LLM_EXTRA_HEADERS", "") or "{}")
except ValueError:
    LLM_HEADERS = {}

SOURCE_LABELS = {
    "openalex": "OpenAlex",
    "crossref": "Crossref",
    "arxiv": "arXiv",
    "europepmc": "Europe PMC",
    "semanticscholar": "Semantic Scholar",
}

_pool = ThreadPoolExecutor(max_workers=12)
_lock = threading.Lock()
_cache: dict[str, tuple[float, object]] = {}
CACHE_TTL = 6 * 3600
_oa_state = {"remaining": None, "reset_at": 0.0}


# ---------------------------------------------------------------- tiện ích
def _cache_get(key: str):
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
    return None


def _cache_put(key: str, val) -> None:
    with _lock:
        if len(_cache) > 2000:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:500]:
                _cache.pop(k, None)
        _cache[key] = (time.time(), val)


def _get(url: str, headers: dict | None = None, timeout: float = TIMEOUT):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), dict(r.headers)


def fold(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower().replace("đ", "d"))
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


VI_DIACRITICS = re.compile(r"[ăâđêôơưàáạảãằắặẳẵầấậẩẫèéẹẻẽềếệểễìíịỉĩòóọỏõồốộổỗờớợởỡùúụủũừứựửữỳýỵỷỹ]", re.I)


def looks_vietnamese(q: str) -> bool:
    return bool(VI_DIACRITICS.search(q or ""))


def strip_tags(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&#39;", "'")
    return re.sub(r"\s+", " ", s).strip()


def norm_doi(d) -> str:
    d = (d or "").strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    return d if d.startswith("10.") else ""


def abstract_from_inverted(inv) -> str:
    if not isinstance(inv, dict):
        return ""
    pos = [(i, w) for w, idx in inv.items() for i in idx]
    return " ".join(w for _, w in sorted(pos))


def paper(**kw) -> dict | None:
    title = strip_tags(kw.get("title") or "")
    if not title:
        return None
    doi = norm_doi(kw.get("doi"))
    year = kw.get("year")
    try:
        year = int(str(year)[:4]) if year else None
    except ValueError:
        year = None
    authors = [strip_tags(a) for a in (kw.get("authors") or []) if a and strip_tags(a)]
    oa_url = kw.get("oa_url") or ""
    url = kw.get("url") or (f"https://doi.org/{doi}" if doi else "")
    return {
        "title": title,
        "authors": authors[:12],
        "authors_total": len(authors),
        "year": year,
        "venue": strip_tags(kw.get("venue") or ""),
        "doi": doi,
        "url": url,
        "oa_url": oa_url,
        "is_oa": bool(kw.get("is_oa") or oa_url),
        "citations": kw.get("citations") if isinstance(kw.get("citations"), int) else None,
        "abstract": strip_tags(kw.get("abstract") or "")[:1500],
        "type": kw.get("type") or "",
        "sources": [kw["source"]],
    }


# ---------------------------------------------------------------- dịch truy vấn
TRANSLATE_SYSTEM = (
    "Bạn là công cụ chuyển truy vấn tìm kiếm học thuật tiếng Việt sang từ khoá tiếng Anh dùng để tìm bài báo khoa học. "
    "Chỉ trả về MỘT dòng gồm 3-10 từ khoá tiếng Anh (thuật ngữ học thuật chuẩn), không giải thích, không dấu ngoặc kép, không đánh số."
)


def translate_query(q: str) -> str | None:
    if not LLM_BASE_URL or not looks_vietnamese(q):
        return None
    key = "tr:" + unicodedata.normalize("NFC", q.lower()).strip()  # giữ dấu: «vi mô» ≠ «vĩ mô»
    hit = _cache_get(key)
    if hit is not None:
        return hit or None
    body = json.dumps({
        "model": LLM_MODEL,
        "messages": [{"role": "system", "content": TRANSLATE_SYSTEM}, {"role": "user", "content": q}],
        "max_tokens": 60, "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()
    out = ""
    try:
        req = urllib.request.Request(LLM_BASE_URL + "/v1/chat/completions", data=body,
                                     headers={"Content-Type": "application/json", "User-Agent": UA, **LLM_HEADERS})
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = json.loads(r.read())["choices"][0]["message"]["content"] or ""
        raw = re.sub(r"<think>[\s\S]*?</think>", " ", raw)
        line = next((l.strip() for l in raw.splitlines() if l.strip()), "")
        line = re.sub(r"^(keywords?|translation|english)\s*[:：-]\s*", "", line, flags=re.I).strip(" \"'“”`*")
        if 2 <= len(line) <= 200 and not VI_DIACRITICS.search(line) and not re.search(r"[぀-ヿ一-鿿]", line):
            out = re.sub(r"\s+", " ", line)
    except Exception:
        out = ""
    _cache_put(key, out)
    return out or None


# ---------------------------------------------------------------- các nguồn
def s_openalex(q: str, o: dict) -> list[dict]:
    rem = _oa_state["remaining"]
    if not OPENALEX_KEY and rem is not None and rem < OPENALEX_RESERVE and time.time() < _oa_state["reset_at"]:
        raise RuntimeError("tạm dừng để giữ hạn mức trong ngày")
    p = {"search": q, "per-page": str(o["limit"]),
         "select": "id,doi,display_name,publication_year,type,cited_by_count,open_access,primary_location,authorships,abstract_inverted_index"}
    f = []
    if o.get("year_from"):
        f.append(f"from_publication_date:{o['year_from']}-01-01")
    if o.get("year_to"):
        f.append(f"to_publication_date:{o['year_to']}-12-31")
    if o.get("oa_only"):
        f.append("is_oa:true")
    if f:
        p["filter"] = ",".join(f)
    if OPENALEX_KEY:
        p["api_key"] = OPENALEX_KEY
    raw, h = _get("https://api.openalex.org/works?" + urllib.parse.urlencode(p))
    try:
        _oa_state["remaining"] = int(h.get("x-ratelimit-remaining") or h.get("X-RateLimit-Remaining"))
        _oa_state["reset_at"] = time.time() + int(h.get("x-ratelimit-reset") or h.get("X-RateLimit-Reset") or 3600)
    except (TypeError, ValueError):
        pass
    out = []
    for r in json.loads(raw).get("results", []):
        loc = r.get("primary_location") or {}
        oa = r.get("open_access") or {}
        p_ = paper(source="openalex", doi=r.get("doi"), title=r.get("display_name"),
                   authors=[(a.get("author") or {}).get("display_name") for a in r.get("authorships") or []],
                   year=r.get("publication_year"), venue=(loc.get("source") or {}).get("display_name"),
                   abstract=abstract_from_inverted(r.get("abstract_inverted_index")),
                   citations=r.get("cited_by_count"), is_oa=oa.get("is_oa") is True,
                   oa_url=(oa.get("oa_url") or loc.get("pdf_url")) if oa.get("is_oa") else "",
                   url=loc.get("landing_page_url"), type=r.get("type"))
        if p_:
            out.append(p_)
    return out


def s_crossref(q: str, o: dict) -> list[dict]:
    p = {"query": q, "rows": str(o["limit"]),
         "select": "DOI,title,author,issued,container-title,abstract,type,license,is-referenced-by-count,URL"}
    f = []
    if o.get("year_from"):
        f.append(f"from-pub-date:{o['year_from']}")
    if o.get("year_to"):
        f.append(f"until-pub-date:{o['year_to']}")
    if o.get("oa_only"):
        f.append("has-license:true")
    if f:
        p["filter"] = ",".join(f)
    raw, _ = _get("https://api.crossref.org/works?" + urllib.parse.urlencode(p))
    out = []
    for r in (json.loads(raw).get("message") or {}).get("items", []):
        lic = r.get("license") or []
        is_open = any(re.search(r"creativecommons\.org|publicdomain", str(l.get("URL", "")), re.I) for l in lic)
        authors = [a.get("name") or " ".join(x for x in (a.get("given"), a.get("family")) if x) for a in r.get("author") or []]
        dp = ((r.get("issued") or {}).get("date-parts") or [[None]])[0]
        p_ = paper(source="crossref", doi=r.get("DOI"), title=(r.get("title") or [""])[0], authors=authors,
                   year=dp[0] if dp else None, venue=(r.get("container-title") or [""])[0],
                   abstract=r.get("abstract"), citations=r.get("is-referenced-by-count"),
                   is_oa=is_open, url=r.get("URL"), type=r.get("type"))
        if p_:
            out.append(p_)
    return out


ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def _arxiv_terms(q: str) -> str:
    toks = [t for t in re.split(r"[^\w]+", fold(q)) if len(t) >= 2][:8]
    return " AND ".join(f"all:{t}" for t in toks) or f"all:{urllib.parse.quote(q)}"


def s_arxiv(q: str, o: dict) -> list[dict]:
    p = {"search_query": _arxiv_terms(q), "start": "0", "max_results": str(min(o["limit"], 30)),
         "sortBy": "relevance"}
    raw, _ = _get("https://export.arxiv.org/api/query?" + urllib.parse.urlencode(p))
    root = ET.fromstring(raw)
    out = []
    for e in root.findall("a:entry", ATOM):
        idurl = (e.findtext("a:id", "", ATOM) or "").strip()
        aid = re.sub(r"v\d+$", "", idurl.replace("http://arxiv.org/abs/", "").replace("https://arxiv.org/abs/", ""))
        year = (e.findtext("a:published", "", ATOM) or "")[:4]
        if o.get("year_from") and year and int(year) < int(o["year_from"]):
            continue
        if o.get("year_to") and year and int(year) > int(o["year_to"]):
            continue
        p_ = paper(source="arxiv", doi=e.findtext("arxiv:doi", "", ATOM), title=e.findtext("a:title", "", ATOM),
                   authors=[a.findtext("a:name", "", ATOM) for a in e.findall("a:author", ATOM)], year=year,
                   venue=e.findtext("arxiv:journal_ref", "", ATOM) or "arXiv (bản thảo)",
                   abstract=e.findtext("a:summary", "", ATOM), is_oa=True,
                   oa_url=f"https://arxiv.org/pdf/{aid}" if aid else "", url=idurl, type="preprint")
        if p_:
            out.append(p_)
    return out


def s_europepmc(q: str, o: dict) -> list[dict]:
    qq = re.sub(r"[^\w ]+", " ", q).strip()
    if o.get("year_from") or o.get("year_to"):
        qq += f" AND (PUB_YEAR:[{o.get('year_from') or 1900} TO {o.get('year_to') or 2100}])"
    if o.get("oa_only"):
        qq += " AND (OPEN_ACCESS:y)"
    p = {"query": qq, "format": "json", "resultType": "core", "pageSize": str(o["limit"])}
    raw, _ = _get("https://www.ebi.ac.uk/europepmc/webservices/rest/search?" + urllib.parse.urlencode(p))
    out = []
    for r in ((json.loads(raw).get("resultList") or {}).get("result") or []):
        is_oa = r.get("isOpenAccess") == "Y" or r.get("inEPMC") == "Y"
        urls = ((r.get("fullTextUrlList") or {}).get("fullTextUrl") or [])
        free = next((u for u in urls if u.get("availabilityCode") == "OA"), None) or next((u for u in urls if u.get("availabilityCode") == "F"), None)
        authors = [a.get("fullName") for a in ((r.get("authorList") or {}).get("author") or [])] or \
            (r.get("authorString") or "").rstrip(".").split(", ")
        src, rid = r.get("source"), r.get("id")
        p_ = paper(source="europepmc", doi=r.get("doi"), title=r.get("title"), authors=authors,
                   year=r.get("pubYear"), venue=((r.get("journalInfo") or {}).get("journal") or {}).get("title"),
                   abstract=r.get("abstractText"), citations=r.get("citedByCount"), is_oa=is_oa,
                   oa_url=(free or {}).get("url", "") if is_oa else "",
                   url=f"https://europepmc.org/article/{src}/{rid}" if src and rid else "",
                   type="preprint" if src == "PPR" else "")
        if p_:
            out.append(p_)
    return out


def s_semanticscholar(q: str, o: dict) -> list[dict]:
    p = {"query": q, "limit": str(o["limit"]),
         "fields": "title,abstract,year,venue,authors,externalIds,citationCount,isOpenAccess,openAccessPdf,url"}
    if o.get("year_from") or o.get("year_to"):
        p["year"] = f"{o.get('year_from') or ''}-{o.get('year_to') or ''}"
    raw, _ = _get("https://api.semanticscholar.org/graph/v1/paper/search?" + urllib.parse.urlencode(p), {"x-api-key": S2_KEY})
    out = []
    for r in json.loads(raw).get("data") or []:
        pdf = (r.get("openAccessPdf") or {}).get("url") or ""
        p_ = paper(source="semanticscholar", doi=(r.get("externalIds") or {}).get("DOI"), title=r.get("title"),
                   authors=[a.get("name") for a in r.get("authors") or []], year=r.get("year"), venue=r.get("venue"),
                   abstract=r.get("abstract"), citations=r.get("citationCount"),
                   is_oa=r.get("isOpenAccess") is True or bool(pdf), oa_url=pdf, url=r.get("url"))
        if p_:
            out.append(p_)
    return out


SOURCES = {"openalex": s_openalex, "crossref": s_crossref, "arxiv": s_arxiv, "europepmc": s_europepmc}
if S2_KEY:
    SOURCES["semanticscholar"] = s_semanticscholar


def available_sources() -> list[dict]:
    return [{"id": k, "label": SOURCE_LABELS[k]} for k in SOURCES]


# ---------------------------------------------------------------- gộp + xếp hạng
STOP = set(("a an the of and or for to in on at by with from is are was were be been this that these those as it its into "
            "over under between about via using use based va cua cac nhung la co mot trong cho den tu voi duoc khi nay do "
            "nhu ve theo tai tren").split())


def tokens(s: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", fold(s)) if len(t) >= 2 and t not in STOP]


def title_key(p: dict) -> str:
    return " ".join(tokens(p["title"]))[:120] + f"|{p['year'] or ''}"


def merge(groups: list[list[dict]]) -> list[dict]:
    by_key: dict[str, dict] = {}
    order: list[str] = []
    for g in groups:
        for p in g:
            k = ("doi:" + p["doi"]) if p["doi"] else ("t:" + title_key(p))
            alt = "t:" + title_key(p)
            cur = by_key.get(k) or by_key.get(alt)
            if not cur:
                by_key[k] = p
                by_key.setdefault(alt, p)
                order.append(k)
                continue
            for s in p["sources"]:
                if s not in cur["sources"]:
                    cur["sources"].append(s)
            for f in ("doi", "venue", "abstract", "oa_url", "url", "year"):
                if not cur.get(f) and p.get(f):
                    cur[f] = p[f]
            if len(p["authors"]) > len(cur["authors"]):
                cur["authors"], cur["authors_total"] = p["authors"], p["authors_total"]
            if p["citations"] is not None and (cur["citations"] is None or p["citations"] > cur["citations"]):
                cur["citations"] = p["citations"]
            cur["is_oa"] = cur["is_oa"] or p["is_oa"]
    seen, out = set(), []
    for k in order:
        p = by_key[k]
        if id(p) not in seen:
            seen.add(id(p))
            out.append(p)
    return out


def rank(papers: list[dict], queries: list[str], sort: str) -> list[dict]:
    qt = set()
    for q in queries:
        qt.update(tokens(q))
    this_year = time.localtime().tm_year
    for p in papers:
        tt, at = set(tokens(p["title"])), set(tokens(p["abstract"]))
        rel = (len(qt & tt) / len(qt) if qt else 0) * 0.7 + (len(qt & at) / len(qt) if qt else 0) * 0.3
        cit = math.log1p(p["citations"] or 0) / math.log1p(5000)
        rec = max(0.0, 1 - (this_year - p["year"]) / 15) if p["year"] else 0
        p["score"] = round(rel * 0.65 + cit * 0.25 + rec * 0.05 + (0.03 if p["is_oa"] else 0) + 0.02 * (len(p["sources"]) - 1), 4)
    if sort == "year":
        return sorted(papers, key=lambda p: (p["year"] or 0, p["score"]), reverse=True)
    if sort == "citations":
        return sorted(papers, key=lambda p: (p["citations"] or 0, p["score"]), reverse=True)
    return sorted(papers, key=lambda p: p["score"], reverse=True)


# ---------------------------------------------------------------- tìm
def search(q: str, year_from: int | None = None, year_to: int | None = None, oa_only: bool = False,
           sources: list[str] | None = None, sort: str = "relevance", limit: int = 25) -> dict:
    q = re.sub(r"\s+", " ", q or "").strip()[:300]
    wanted = [s for s in (sources or SOURCES.keys()) if s in SOURCES] or list(SOURCES)
    opts = {"year_from": year_from, "year_to": year_to, "oa_only": oa_only, "limit": max(5, min(limit, 50))}
    ckey = json.dumps([unicodedata.normalize("NFC", q.lower()), year_from, year_to, oa_only, sorted(wanted), opts["limit"]])
    cached = _cache_get("s:" + ckey)
    if cached is not None:
        res = dict(cached)
        res["results"] = rank([dict(p) for p in res["results"]], [q, res.get("translated") or ""], sort)
        res["cached"] = True
        return res

    translated = translate_query(q)
    eq = translated or q
    jobs = {}
    t0 = time.time()
    for sid in wanted:
        jobs[_pool.submit(SOURCES[sid], eq, opts)] = sid
        if sid == "crossref" and translated:  # thêm lượt tìm nguyên văn tiếng Việt (tạp chí trong nước có DOI)
            jobs[_pool.submit(SOURCES[sid], q, {**opts, "limit": 15})] = sid
    done, pending = wait(list(jobs), timeout=TIMEOUT + 3)
    status: dict[str, dict] = {sid: {"id": sid, "label": SOURCE_LABELS[sid], "count": 0, "error": None} for sid in wanted}
    groups = []
    for fut, sid in jobs.items():
        if fut in pending:
            status[sid]["error"] = status[sid]["error"] or "quá thời gian chờ"
            continue
        try:
            got = fut.result()
            status[sid]["count"] += len(got)
            groups.append(got)
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "429" in msg:
                msg = "nguồn đang giới hạn lượt gọi, thử lại sau"
            elif "timed out" in msg.lower():
                msg = "quá thời gian chờ"
            status[sid]["error"] = msg[:120]
    for st in status.values():  # một trong hai lượt (dịch / nguyên văn) có kết quả thì coi như nguồn chạy được
        if st["count"]:
            st["error"] = None
    merged = merge(groups)
    if oa_only:
        merged = [p for p in merged if p["is_oa"]]
    res = {
        "query": q,
        "translated": translated,
        "total": len(merged),
        "results": merged,
        "sources": list(status.values()),
        "took_ms": int((time.time() - t0) * 1000),
    }
    if any(not s["error"] for s in status.values()):
        _cache_put("s:" + ckey, {**res, "results": [dict(p) for p in merged]})
    res["results"] = rank(merged, [q, translated or ""], sort)
    return res
