"""
Tra cứu học liệu mở bên ngoài: sách, giáo trình, chương sách đọc được miễn phí.

Nguồn (đã kiểm tra truy cập được từ máy chủ):
- OpenStax: giáo trình đại học mở (danh mục ~100 cuốn, tải 1 lần rồi lọc tại chỗ), có PDF và bản đọc trực tuyến.
- Open Library: sách đọc tự do hoặc mượn đọc trực tuyến (cần tài khoản Open Library miễn phí).
- OpenAlex: sách / chương sách truy cập mở (gồm phần lớn sách của DOAB, OAPEN, nhà xuất bản đại học).
DOAB và OAPEN không mở REST API cho địa chỉ máy chủ này (trả 403), nên lấy gián tiếp qua OpenAlex.

Truy vấn tiếng Việt: bỏ các từ chỉ loại tài liệu («giáo trình», «sách», «bài giảng»…) rồi chuyển sang cụm từ
tiếng Anh ngắn kiểu tên môn học bằng LLM nội bộ. Gộp trùng theo ISBN / DOI / nhan đề. Chỉ gửi ra ngoài chính truy vấn.
"""
from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from concurrent.futures import wait

import external as ex

SOURCE_LABELS = {"openstax": "OpenStax", "openlibrary": "Open Library", "openalex": "OpenAlex"}
KIND_LABELS = {"textbook": "Giáo trình", "book": "Sách", "chapter": "Chương sách"}


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", (s or "").lower()).strip()


# ---------------------------------------------------------------- hiểu truy vấn
TEXTBOOK_RE = re.compile(r"\b(giáo trình|bài giảng|sách giáo khoa|textbooks?|coursebooks?)\b")
NEU_RE = re.compile(r"\b(của\s+)?(trường\s+)?(đại học kinh tế quốc dân|đh\s*ktqd|đhktqd|neu)\b")
LEAD_RE = re.compile(
    r"^(tìm\s+|cho\s+(tôi|mình|em)\s+|tìm\s+giúp\s+)?(các\s+|những\s+|một\s+số\s+)?"
    r"(giáo trình|bài giảng|sách giáo khoa|sách tham khảo|sách|tài liệu|học liệu|ebooks?|textbooks?|books?)"
    r"(\s+(môn|về|học|tham khảo|điện tử|mở))*\s+"
)
TAIL_RE = re.compile(r"\s+(textbooks?|books?|ebooks?|giáo trình|sách)$")


def parse_query(q: str) -> tuple[str, bool]:
    """Trả về (chủ đề đã bỏ từ chỉ loại tài liệu, có ý tìm giáo trình hay không)."""
    s = nfc(q)
    textbook = bool(TEXTBOOK_RE.search(s))
    s = NEU_RE.sub(" ", s)
    s = re.sub(r"\bgiáo trình\b|\bbài giảng\b|\bsách giáo khoa\b", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    for _ in range(2):
        s = LEAD_RE.sub("", s + " ").strip()
        s = TAIL_RE.sub("", s).strip()
    s = s.strip(" ,.;:-\"'“”")
    return (s if len(s) >= 2 else nfc(q)), textbook


BOOK_TRANSLATE_SYSTEM = (
    "Bạn chuyển chủ đề sách/giáo trình tiếng Việt thành cụm từ khoá tiếng Anh NGẮN (1-4 từ), giống tên môn học "
    "hoặc tên sách, dùng để tìm sách. Ví dụ: kinh tế vi mô -> microeconomics; kinh tế vĩ mô -> macroeconomics; "
    "nguyên lý kế toán -> principles of accounting; quản trị marketing -> marketing management; "
    "xác suất thống kê -> probability and statistics; lý thuyết tài chính tiền tệ -> money and banking. "
    "Giữ đúng nghĩa (vi mô khác vĩ mô). Chỉ trả về MỘT dòng, không giải thích, không dấu ngoặc kép."
)


def translate_book(topic: str) -> str | None:
    if not ex.LLM_BASE_URL or not ex.looks_vietnamese(topic):
        return None
    key = "trb:" + nfc(topic)  # KHÔNG bỏ dấu: «vi mô» và «vĩ mô» là hai môn khác nhau
    hit = ex._cache_get(key)
    if hit is not None:
        return hit or None
    body = json.dumps({
        "model": ex.LLM_MODEL,
        "messages": [{"role": "system", "content": BOOK_TRANSLATE_SYSTEM}, {"role": "user", "content": topic}],
        "max_tokens": 30, "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()
    out = ""
    try:
        req = urllib.request.Request(ex.LLM_BASE_URL + "/v1/chat/completions", data=body,
                                     headers={"Content-Type": "application/json", "User-Agent": ex.UA, **ex.LLM_HEADERS})
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = json.loads(r.read())["choices"][0]["message"]["content"] or ""
        raw = re.sub(r"<think>[\s\S]*?</think>", " ", raw)
        line = next((l.strip() for l in raw.splitlines() if l.strip()), "")
        line = re.sub(r"^.*?->\s*", "", line)
        line = re.sub(r"^(keywords?|translation|english)\s*[:：-]\s*", "", line, flags=re.I).strip(" \"'“”`*.")
        if 2 <= len(line) <= 80 and not ex.VI_DIACRITICS.search(line) and not re.search(r"[぀-ヿ一-鿿]", line):
            out = re.sub(r"\s+", " ", line)
    except Exception:
        out = ""
    ex._cache_put(key, out)
    return out or None


# ---------------------------------------------------------------- tiện ích
def stem(t: str) -> str:
    return t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t


def toks(s: str) -> set[str]:
    return {stem(t) for t in ex.tokens(s)}


def item(**kw) -> dict | None:
    title = ex.strip_tags(kw.get("title") or "")
    if not title:
        return None
    year = kw.get("year")
    try:
        year = int(str(year)[:4]) if year else None
    except ValueError:
        year = None
    authors = [ex.strip_tags(a) for a in (kw.get("authors") or []) if a and ex.strip_tags(a)]
    isbns = []
    for i in kw.get("isbn") or []:
        d = re.sub(r"[^0-9Xx]", "", str(i)).upper()
        if len(d) in (10, 13) and d not in isbns:
            isbns.append(d)
    kind = kw.get("kind") or "book"
    return {
        "title": title,
        "subtitle": ex.strip_tags(kw.get("subtitle") or ""),
        "authors": authors[:10],
        "authors_total": len(authors),
        "year": year,
        "publisher": ex.strip_tags(kw.get("publisher") or ""),
        "kind": kind,
        "kind_label": KIND_LABELS.get(kind, "Sách"),
        "license": kw.get("license") or "",
        "access": kw.get("access") or "open",  # open = đọc tự do; borrow = mượn đọc (cần tài khoản)
        "read_url": kw.get("read_url") or "",
        "pdf_url": kw.get("pdf_url") or "",
        "doi": ex.norm_doi(kw.get("doi")),
        "isbn": isbns[:4],
        "cover": kw.get("cover") or "",
        "language": kw.get("language") or "",
        "subjects": [s for s in (kw.get("subjects") or []) if s][:6],
        "sources": [kw["source"]],
    }


def _in_years(y, o) -> bool:
    if not y:
        return True
    if o.get("year_from") and y < o["year_from"]:
        return False
    if o.get("year_to") and y > o["year_to"]:
        return False
    return True


# ---------------------------------------------------------------- các nguồn
def _openstax_catalog() -> list[dict]:
    hit = ex._cache_get("openstax:catalog")
    if hit is not None:
        return hit
    raw, _ = ex._get("https://openstax.org/apps/cms/api/books/?format=json", timeout=15)
    books = [b for b in json.loads(raw).get("books", []) if b.get("book_state") == "live"]
    ex._cache_put("openstax:catalog", books)
    return books


def s_openstax(q: str, o: dict) -> list[dict]:
    qt = toks(q)
    if not qt:
        return []
    out = []
    for b in _openstax_catalog():
        tt = toks(b.get("title") or "")
        cats = toks(" ".join((b.get("subject_categories") or []) + (b.get("subjects") or [])))
        cover = len(qt & tt) / len(qt) + 0.5 * len(qt & cats) / len(qt)
        if cover < 0.5:
            continue
        year = None
        m = re.match(r"(\d{4})", str(b.get("last_updated_pdf") or ""))
        if m:
            year = int(m.group(1))
        if not _in_years(year, o):
            continue
        slug = (b.get("slug") or "").split("/")[-1]
        it = item(source="openstax", title=b.get("title"), authors=["OpenStax"], publisher="OpenStax (Rice University)",
                  year=year, kind="textbook", license="Creative Commons", access="open",
                  read_url=b.get("webview_rex_link") or b.get("webview_link") or (f"https://openstax.org/details/books/{slug}" if slug else ""),
                  pdf_url=b.get("high_resolution_pdf_url") or b.get("pdf_url") or "", cover=b.get("cover_url") or "",
                  language="en", subjects=b.get("subject_categories") or b.get("subjects"))
        if it:
            out.append(it)
    return out


def s_openlibrary(q: str, o: dict) -> list[dict]:
    qq = q + " ebook_access:[borrowable TO *]"
    if o.get("year_from") or o.get("year_to"):
        qq += f" first_publish_year:[{o.get('year_from') or 1000} TO {o.get('year_to') or 2100}]"
    p = {"q": qq, "limit": str(min(o["limit"], 40)),
         "fields": "key,title,subtitle,author_name,first_publish_year,publisher,isbn,ebook_access,ia,lending_identifier_s,language,cover_i,subject"}
    raw, _ = ex._get("https://openlibrary.org/search.json?" + urllib.parse.urlencode(p))
    out = []
    for d in json.loads(raw).get("docs", []):
        acc = d.get("ebook_access")
        if acc not in ("public", "borrowable"):
            continue
        ia = d.get("lending_identifier_s") or (d.get("ia") or [None])[0]
        if acc == "public" and ia:
            read = f"https://archive.org/details/{ia}"
        else:
            read = f"https://openlibrary.org{d.get('key')}" if d.get("key") else ""
        it = item(source="openlibrary", title=d.get("title"), subtitle=d.get("subtitle"), authors=d.get("author_name"),
                  year=d.get("first_publish_year"), publisher=(d.get("publisher") or [""])[0], isbn=d.get("isbn"),
                  kind="book", access="open" if acc == "public" else "borrow",
                  license="",  # Open Library không ghi giấy phép; quyền đọc thể hiện qua access
                  read_url=read, cover=f"https://covers.openlibrary.org/b/id/{d['cover_i']}-M.jpg" if d.get("cover_i") else "",
                  language=",".join((d.get("language") or [])[:2]), subjects=(d.get("subject") or [])[:6])
        if it:
            out.append(it)
    return out


def lic_label(lic) -> str:
    lic = (lic or "").lower()
    if not lic or lic in ("other-oa", "implied-oa", "publisher-specific-oa", "unspecified-oa"):
        return "Truy cập mở" if lic else ""
    if lic.startswith("cc"):
        return lic.upper().replace("-", " ")
    return "Phạm vi công cộng" if lic in ("public-domain", "pd") else lic


BAD_OA_URL = re.compile(r"gbv\.de/dms|/toc/|\btoc\.pdf|tableofcontents", re.I)


def s_openalex(q: str, o: dict) -> list[dict]:
    st = ex._oa_state
    if not ex.OPENALEX_KEY and st["remaining"] is not None and st["remaining"] < ex.OPENALEX_RESERVE and time.time() < st["reset_at"]:
        raise RuntimeError("tạm dừng để giữ hạn mức trong ngày")
    f = ["type:book|book-chapter", "is_oa:true"]
    if o.get("year_from"):
        f.append(f"from_publication_date:{o['year_from']}-01-01")
    if o.get("year_to"):
        f.append(f"to_publication_date:{o['year_to']}-12-31")
    p = {"search": q, "filter": ",".join(f), "per-page": str(o["limit"]),
         "select": "id,doi,display_name,publication_year,type,open_access,primary_location,best_oa_location,authorships,language"}
    if ex.OPENALEX_KEY:
        p["api_key"] = ex.OPENALEX_KEY
    raw, h = ex._get("https://api.openalex.org/works?" + urllib.parse.urlencode(p))
    try:
        st["remaining"] = int(h.get("x-ratelimit-remaining") or h.get("X-RateLimit-Remaining"))
        st["reset_at"] = time.time() + int(h.get("x-ratelimit-reset") or h.get("X-RateLimit-Reset") or 3600)
    except (TypeError, ValueError):
        pass
    out = []
    for r in json.loads(raw).get("results", []):
        loc = r.get("primary_location") or {}
        best = r.get("best_oa_location") or {}
        src = loc.get("source") or {}
        oa_url = (r.get("open_access") or {}).get("oa_url") or ""
        pdf = best.get("pdf_url") or ""
        read = best.get("landing_page_url") or oa_url or loc.get("landing_page_url") or ""
        if BAD_OA_URL.search(pdf or "") or BAD_OA_URL.search(read or ""):
            continue  # chỉ là mục lục, không phải toàn văn
        if not (pdf or read or r.get("doi")):
            continue
        kind = "chapter" if r.get("type") == "book-chapter" else "book"
        it = item(source="openalex", title=r.get("display_name"),
                  authors=[(a.get("author") or {}).get("display_name") for a in r.get("authorships") or []],
                  year=r.get("publication_year"), publisher=src.get("host_organization_name") or src.get("display_name"),
                  kind=kind, license=lic_label(best.get("license")), access="open",
                  read_url=read or (f"https://doi.org/{ex.norm_doi(r.get('doi'))}" if r.get("doi") else ""),
                  pdf_url=pdf, doi=r.get("doi"), language=r.get("language") or "",
                  subtitle=(src.get("display_name") if kind == "chapter" else ""))
        if it:
            out.append(it)
    return out


SOURCES = {"openstax": s_openstax, "openlibrary": s_openlibrary, "openalex": s_openalex}


def available_sources() -> list[dict]:
    return [{"id": k, "label": SOURCE_LABELS[k]} for k in SOURCES]


# ---------------------------------------------------------------- gộp + xếp hạng
def _keys(b: dict) -> list[str]:
    ks = ["isbn:" + i for i in b["isbn"]]
    if b["doi"]:
        ks.append("doi:" + b["doi"])
    first = (ex.tokens(b["authors"][0])[-1:] or [""])[0] if b["authors"] else ""
    ks.append("t:" + " ".join(ex.tokens(b["title"]))[:100] + "|" + first)
    return ks


def merge(groups: list[list[dict]]) -> list[dict]:
    idx: dict[str, dict] = {}
    out: list[dict] = []
    for g in groups:
        for b in g:
            ks = _keys(b)
            cur = next((idx[k] for k in ks if k in idx), None)
            if not cur:
                out.append(b)
                for k in ks:
                    idx[k] = b
                continue
            for s in b["sources"]:
                if s not in cur["sources"]:
                    cur["sources"].append(s)
            for f in ("pdf_url", "doi", "publisher", "year", "cover", "license", "subtitle", "language"):
                if not cur.get(f) and b.get(f):
                    cur[f] = b[f]
            if cur["access"] != "open" and b["access"] == "open" and b["read_url"]:
                cur["access"], cur["read_url"], cur["license"] = "open", b["read_url"], b["license"] or cur["license"]
            if b["kind"] == "textbook":
                cur["kind"], cur["kind_label"] = "textbook", KIND_LABELS["textbook"]
            for i in b["isbn"]:
                if i not in cur["isbn"]:
                    cur["isbn"].append(i)
            for k in ks:
                idx.setdefault(k, cur)
    return out


TEXTBOOK_TITLE = re.compile(r"\b(textbook|principles|introduction|introductory|fundamentals|essentials|foundations)\b", re.I)


def rank(books: list[dict], queries: list[str], textbook: bool, sort: str) -> list[dict]:
    qt: set[str] = set()
    for q in queries:
        qt |= toks(q)
    this_year = time.localtime().tm_year
    for b in books:
        tt = toks(b["title"] + " " + b["subtitle"])
        st = toks(" ".join(b["subjects"]))
        rel = (len(qt & tt) / len(qt) if qt else 0) * 0.85 + (len(qt & st) / len(qt) if qt else 0) * 0.15
        rec = max(0.0, 1 - (this_year - b["year"]) / 30) if b["year"] else 0.3
        bonus = 0.0
        if textbook and (b["kind"] == "textbook" or TEXTBOOK_TITLE.search(b["title"])):
            bonus += 0.12
        if textbook and b["kind"] == "textbook":
            bonus += 0.08  # giáo trình đại học mở (OpenStax) có toàn văn PDF
        if b["kind"] == "chapter":
            bonus -= 0.05
        bonus += 0.06 if b["pdf_url"] else 0
        bonus += 0.04 if b["access"] == "open" else 0
        b["score"] = round(rel * 0.7 + rec * 0.05 + bonus + 0.03 * (len(b["sources"]) - 1), 4)
        b["_rel"] = rel
    if any(b["_rel"] > 0 for b in books):
        books = [b for b in books if b["_rel"] > 0]
    for b in books:
        b.pop("_rel", None)
    if sort == "year":
        return sorted(books, key=lambda b: (b["year"] or 0, b["score"]), reverse=True)
    return sorted(books, key=lambda b: b["score"], reverse=True)


# ---------------------------------------------------------------- tìm
def search(q: str, year_from: int | None = None, year_to: int | None = None, pdf_only: bool = False,
           sources: list[str] | None = None, sort: str = "relevance", limit: int = 25) -> dict:
    q = re.sub(r"\s+", " ", q or "").strip()[:300]
    wanted = [s for s in (sources or SOURCES.keys()) if s in SOURCES] or list(SOURCES)
    opts = {"year_from": year_from, "year_to": year_to, "limit": max(5, min(limit, 40))}
    topic, textbook = parse_query(q)
    ckey = "oer:" + json.dumps([nfc(q), year_from, year_to, sorted(wanted), opts["limit"]])
    cached = ex._cache_get(ckey)
    if cached is not None:
        res = dict(cached)
        books = [dict(b, sources=list(b["sources"])) for b in res["results"]]
        if pdf_only:
            books = [b for b in books if b["pdf_url"]]
        res["results"] = rank(books, [res.get("translated") or topic], textbook, sort)
        res["total"] = len(res["results"])
        res["cached"] = True
        return res

    t0 = time.time()
    translated = translate_book(topic)
    eq = translated or topic
    jobs = {ex._pool.submit(SOURCES[sid], eq, opts): sid for sid in wanted}
    done, pending = wait(list(jobs), timeout=ex.TIMEOUT + 3)
    status = {sid: {"id": sid, "label": SOURCE_LABELS[sid], "count": 0, "error": None} for sid in wanted}
    groups = []
    for fut, sid in jobs.items():
        if fut in pending:
            status[sid]["error"] = "quá thời gian chờ"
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
    merged = merge(groups)
    res = {
        "query": q,
        "topic": topic,
        "translated": translated,
        "textbook": textbook,
        "results": merged,
        "sources": list(status.values()),
        "took_ms": int((time.time() - t0) * 1000),
    }
    if any(not s["error"] for s in status.values()):
        ex._cache_put(ckey, {**res, "results": [dict(b, sources=list(b["sources"])) for b in merged]})
    books = [b for b in merged if b["pdf_url"]] if pdf_only else merged
    res["results"] = rank(books, [translated or topic], textbook, sort)  # đã dịch thì xếp theo từ khoá tiếng Anh
    res["total"] = len(res["results"])
    return res
