"""
Backend API tra cứu tài liệu thư viện.
Đọc các file Excel/CSV từ thư mục cấu hình và cung cấp API tìm kiếm.
"""
from pathlib import Path
from typing import Any
import os
import re
import threading
import unicodedata

import pandas as pd
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel

load_dotenv()

# Thư mục chứa file Excel/CSV: mặc định dùng thư mục data cùng cấp với main.py (dữ liệu nhúng trong repo)
_DEFAULT_BUNDLED = (Path(__file__).resolve().parent / "data").as_posix()
DATA_DIR = os.environ.get("LIBRARY_DATA_DIR", _DEFAULT_BUNDLED)

# Không hard-code danh sách file: tự quét MỌI file .xlsx/.csv trong DATA_DIR (mỗi sheet = 1 nguồn).
# Cột chuẩn tổng hợp từ mọi schema (MARC sách, KBART vendor, DSpace dc.* thư viện số) để hiển thị/tìm nhất quán.
# Thứ tự ứng viên = ưu tiên; lấy giá trị non-empty đầu tiên. So khớp theo TÊN CỘT chuẩn hóa (chính xác).
CANONICAL_FIELDS: dict[str, list[str]] = {
    "Nhan đề": [
        "nhan đề", "tên sách", "title", "publication_title", "tên tạp chí",
        "tên tạp chí (cập nhật 2025)", "tên học phần",
        "dc.title[vi]", "dc.title[]", "dc.title", "dc.title.alternative[vi]",
    ],
    "Tác giả": [
        "tác giả", "tác giả /\nlần xuất bản", "author", "author/editor", "first_author",
        "dc.contributor.author[]", "dc.contributor.author",
    ],
    "Chủ đề": [
        "chủ đề", "chủ đề (cập nhật 2025)", "chủ đề/từ khóa", "subject", "subjects",
        "từ khóa", "major.name", "dc.subject[vi]", "dc.subject[]", "dc.subject",
    ],
    "Năm XB": [
        "năm xb", "năm xuất bản", "publication year", "dc.date.issued[]", "dc.date.issued",
    ],
    "Link": [
        "url", "link", "title_url", "dc.identifier.uri[vi]", "dc.identifier.uri[]",
        "dc.identifier.uri", "dc.relation.uri",
    ],
    "Người hướng dẫn": [
        "người hướng dẫn", "dc.contributor.advisor[]", "dc.contributor.advisor",
    ],
    "Nhà xuất bản": [
        "nhà xuất bản", "nxb", "dc.publisher[vi]", "dc.publisher[]", "dc.publisher",
    ],
    "Loại tài liệu": [
        "loại tài liệu", "loại", "dc.type[vi]", "dc.type[]", "dc.type",
    ],
    "Mã tài liệu": [
        "dc.identifier.barcode[]", "dc.identifier.barcode",
    ],
    "Tóm tắt": [
        "tóm tắt", "dc.description.abstract[]", "dc.description.abstract",
    ],
}

# Ẩn các cột metadata kỹ thuật khỏi hiển thị (đã gộp phần hữu ích sang cột tiếng Việt ở trên).
# Vẫn tìm kiếm được vì search dùng blob riêng, không phụ thuộc cột hiển thị.
_HIDE_COL_PREFIXES = ("dc.", "dspace.", "relation.", "person.", "neu.", "dlc.")
_HIDE_COL_EXACT = {"major.code", "major.name", "subject.code", "specialization.name"}


def _is_hidden_col(name: str) -> bool:
    n = _normalize_text(name)
    return n.startswith(_HIDE_COL_PREFIXES) or n in _HIDE_COL_EXACT

# Giới hạn độ dài blob/dòng (ký tự) để chặn RAM khi có cột tóm tắt/mục lục dài (luận văn).
MAX_BLOB_CHARS = 3000

# Nhóm hiển thị (tab) — gộp 25 nguồn về ~8 loại dễ nhìn. Thứ tự = thứ tự tab.
CATEGORY_ORDER = [
    "Sách in", "Ebook / CSDL", "Tạp chí", "Luận văn", "Luận án",
    "Chuyên đề TN", "NCKH", "Học liệu mở (OER)", "Khác",
]


def _categorize(name: str) -> str:
    """Suy ra nhóm hiển thị (tab) từ tên nguồn/sheet."""
    n = _normalize_text(name)
    if "luận án" in n:
        return "Luận án"
    if "luận văn" in n:
        return "Luận văn"
    if "chuyên đề" in n:
        return "Chuyên đề TN"
    if "oer" in n or "học liệu mở" in n:
        return "Học liệu mở (OER)"
    if "nckh" in n:
        return "NCKH"
    if "tạp chí" in n or "journal" in n or "sage" in n or "emerald" in n:
        return "Tạp chí"
    if n.startswith("sách") or "sách tiếng" in n or "sách in" in n:
        return "Sách in"
    if any(k in n for k in ("proquest", "springer", "elsevier", "igpublish", "cambridge", "ebook", "etextbook")):
        return "Ebook / CSDL"
    return "Khác"


# Số bản ghi tối đa trả về cho MỖI nhóm (để tab nào cũng có nội dung, không bị nhóm khác chiếm hết).
PER_CATEGORY_CAP = 80

app = FastAPI(title="Tra cứu tài liệu thư viện", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Kết quả một lần tìm nặng 0,8–1,4 MB khi chưa nén.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)

# Cache: { "source_id": { "name": str, "df": DataFrame } }
_sources: dict[str, dict[str, Any]] = {}
_load_lock = threading.Lock()


@app.on_event("startup")
def _warm_up() -> None:
    """Nạp dữ liệu ngay khi khởi động để người tìm đầu tiên không phải chờ."""
    threading.Thread(target=_load_sources, daemon=True).start()

# Gợi ý thông minh: danh sách chuỗi (tên sách, tác giả, chủ đề) để autocomplete
_suggestion_terms: list[str] = []
_suggestion_keys: list[tuple[str, str]] = []  # (đã chuẩn hóa, đã bỏ dấu), song song với _suggestion_terms
MAX_SUGGESTION_TERMS = 35_000
SUGGESTION_COLUMN_PATTERNS = {
    "title": ["tên sách", "title", "nhan đề", "nhan de", "tên tạp chí", "tên học phần", "nhan ??", "nhan de"],
    "author": ["tác giả", "tac gia", "author", "tác giả khác", "tác gi?"],
    "subject": ["chủ đề", "chu de", "subject", "subjects", "từ khóa", "tu khoa", "ch? ??", "ch? ??/t? khóa"],
}


_TONE = {new: old for new, old in zip(
    "oà oá oả oã oạ oè oé oẻ oẽ oẹ uỳ uý uỷ uỹ uỵ".split(), "òa óa ỏa õa ọa òe óe ỏe õe ọe ùy úy ủy ũy ụy".split())}
_TONE_RX = re.compile("|".join(_TONE))


def _normalize_text(s: str) -> str:
    """Chuẩn hóa để tìm tiếng Việt chính xác: Unicode NFC, và hai kiểu đặt dấu «hoá»/«hóa», «thuỷ»/«thủy» về một."""
    if not s or not isinstance(s, str):
        return ""
    return _TONE_RX.sub(lambda m: _TONE[m.group()], unicodedata.normalize("NFC", str(s).strip().lower()))


def _fold(s: str) -> str:
    """Bỏ dấu tiếng Việt: «Kinh tế vĩ mô» → «kinh te vi mo»."""
    s = unicodedata.normalize("NFD", _normalize_text(s).replace("đ", "d"))
    return "".join(c for c in s if not unicodedata.combining(c))


def _name_key(s: str) -> str:
    """«Nguyễn, Văn Ngọc» và «Nguyễn Văn Ngọc» là một."""
    return " ".join(re.sub(r"[^\w\s]", " ", _normalize_text(s)).split())


def _safe_read_csv(path: Path) -> pd.DataFrame | None:
    # Thử cp1258 (Vietnamese Windows), utf-8, cp1252 để đọc đúng tiếng Việt
    for encoding in ("cp1258", "utf-8", "utf-8-sig", "cp1252", "latin1"):
        try:
            df = pd.read_csv(
                path,
                encoding=encoding,
                on_bad_lines="skip",
                low_memory=False,
            )
            if df.empty or len(df.columns) < 2:
                continue
            return df
        except Exception:
            continue
    return None


def _safe_read_excel(path: Path) -> pd.DataFrame | None:
    try:
        df = pd.read_excel(path, engine="openpyxl", header=0)
        if df.empty:
            return None
        return df
    except Exception:
        return None


def _clean_df(df: pd.DataFrame) -> pd.DataFrame:
    """Mọi cột thành chuỗi, strip, bỏ 'nan'."""
    df.columns = [str(c) for c in df.columns]
    for c in df.columns:
        col = df[c].fillna("").astype(str)
        col = col.str.strip().replace(r"^nan$", "", regex=True)
        # Excel đọc số nguyên (năm, barcode) thành float -> bỏ đuôi '.0' (vd 2010.0 -> 2010).
        col = col.str.replace(r"^(\d+)\.0$", r"\1", regex=True)
        df[c] = col
    return df


def _synthesize_canonical(df: pd.DataFrame) -> pd.DataFrame:
    """Thêm cột chuẩn (Nhan đề/Tác giả/...) coalesce từ các schema khác nhau, nếu chưa có."""
    norm_map = {_normalize_text(str(c)): c for c in df.columns}
    for canon, cands in CANONICAL_FIELDS.items():
        if canon in df.columns and (df[canon].astype(str).str.strip() != "").any():
            continue
        val: pd.Series | None = None
        for cand in cands:
            c = norm_map.get(cand)
            if c is None:
                continue
            cur = df[c].astype(str).str.strip()
            val = cur.copy() if val is None else val.where(val != "", cur)
        if val is not None and (val != "").any():
            df[canon] = val
    return df


def _build_blob(df: pd.DataFrame) -> pd.Series:
    """Chuỗi tìm kiếm đã chuẩn hóa/dòng. Cột chuẩn (tên/tác giả/chủ đề/năm) ĐƯA LÊN ĐẦU rồi
    mới tới các cột còn lại, sau đó cắt MAX_BLOB_CHARS — để tiêu đề luôn còn trong cửa sổ tìm kiếm
    kể cả dòng DSpace có tóm tắt/mục lục rất dài đứng trước."""
    lead_cols = [c for c in CANONICAL_FIELDS if c in df.columns]
    rest_cols = [c for c in df.columns if c not in lead_cols and not str(c).startswith("_")]
    ordered = lead_cols + rest_cols

    def join_row(r: pd.Series) -> str:
        s = " ".join(v for v in (r[c] for c in ordered) if v and str(v).lower() != "nan")
        return _normalize_text(s[:MAX_BLOB_CHARS])

    return df[ordered].apply(join_row, axis=1)


def _col(df: pd.DataFrame, name: str) -> pd.Series:
    return df[name] if name in df.columns else pd.Series("", index=df.index)


def _add_source(target: dict[str, dict[str, Any]], idx: int, name: str, df: pd.DataFrame | None) -> None:
    if df is None or df.empty:
        return
    df = _clean_df(df)
    df = _synthesize_canonical(df)
    source_id = str(idx) + "_" + re.sub(r"[^\w\-]", "_", name)[:40]
    title, author, subject = _col(df, "Nhan đề"), _col(df, "Tác giả"), _col(df, "Chủ đề")
    year = _col(df, "Năm XB").where(_col(df, "Năm XB") != "", _col(df, "Xuất bản"))
    target[source_id] = {
        "name": name, "df": df, "blob": _build_blob(df), "category": _categorize(name),
        "title": title.map(_normalize_text), "title_fold": title.map(_fold),
        "meta_fold": (title + " " + author + " " + subject).map(_fold),
        "author_key": author.map(_name_key), "subject_key": subject.map(_name_key),
        "year": pd.to_numeric(year.str.extract(r"((?:19|20)\d\d)\D*$")[0], errors="coerce").fillna(0),
    }


def _load_sources() -> dict[str, dict[str, Any]]:
    global _sources
    if _sources:
        return _sources
    with _load_lock:  # người đến trong lúc đang nạp thì chờ, không nhận dữ liệu thiếu
        if not _sources:
            _sources = _read_sources()
            _build_suggestion_terms()
    return _sources


def _read_sources() -> dict[str, dict[str, Any]]:
    target: dict[str, dict[str, Any]] = {}
    root = Path(DATA_DIR)
    if not root.exists():
        return target
    idx = 0
    for path in sorted(root.iterdir()):
        if path.name.startswith("~$") or path.name.startswith("."):
            continue
        suf = path.suffix.lower()
        try:
            if suf == ".csv":
                _add_source(target, idx, path.stem, _safe_read_csv(path))
                idx += 1
            elif suf in (".xlsx", ".xls"):
                # Đọc TẤT CẢ sheet; workbook nhiều sheet -> mỗi sheet 1 nguồn (đặt tên theo sheet).
                sheets = pd.read_excel(path, sheet_name=None, engine="openpyxl")
                multi = len(sheets) > 1
                for sname, df in sheets.items():
                    name = str(sname).strip() if multi else path.stem
                    _add_source(target, idx, name, df)
                    idx += 1
        except Exception as e:  # noqa: BLE001
            print(f"Không đọc được {path.name}: {type(e).__name__}", flush=True)
            continue
    return target


def _col_matches_pattern(col_name: str, patterns: list[str]) -> bool:
    cn = _normalize_text(col_name)
    return any(p in cn or cn in p for p in patterns)


def _build_suggestion_terms() -> None:
    global _suggestion_terms, _suggestion_keys
    if _suggestion_terms:
        return
    seen: set[str] = set()
    out: list[str] = []
    max_rows_per_source = 2500
    for data in _sources.values():
        df = data["df"]
        if len(df) > max_rows_per_source:
            df = df.head(max_rows_per_source)
        title_cols = [c for c in df.columns if _col_matches_pattern(str(c), SUGGESTION_COLUMN_PATTERNS["title"])]
        author_cols = [c for c in df.columns if _col_matches_pattern(str(c), SUGGESTION_COLUMN_PATTERNS["author"])]
        subject_cols = [c for c in df.columns if _col_matches_pattern(str(c), SUGGESTION_COLUMN_PATTERNS["subject"])]
        for _, row in df.iterrows():
            if len(out) >= MAX_SUGGESTION_TERMS:
                break
            for c in title_cols + author_cols + subject_cols:
                val = row.get(c)
                if pd.isna(val) or not str(val).strip():
                    continue
                s = str(val).strip()
                if len(s) < 2 or len(s) > 300:
                    continue
                for part in re.split(r"[;,]|\s*/\s*", s):
                    part = part.strip(' ".')
                    if 2 <= len(part) <= 200 and part.lower() not in seen:
                        seen.add(part.lower())
                        out.append(part)
                        if len(out) >= MAX_SUGGESTION_TERMS:
                            break
            if len(out) >= MAX_SUGGESTION_TERMS:
                break
    _suggestion_keys = [(_normalize_text(t), _fold(t)) for t in out]
    _suggestion_terms = out


def _row_to_record(source_id: str, source_name: str, row: pd.Series) -> dict:
    rec = {"_source_id": source_id, "_source_name": source_name}
    for k, v in row.items():
        ks = str(k).strip()
        if ks.startswith("_") or _is_hidden_col(ks):  # bỏ cột nội bộ (_blob) + metadata kỹ thuật (dc.*, ...)
            continue
        val = str(v).strip() if pd.notna(v) else ""
        if val and val.lower() != "nan":
            rec[ks] = val
    return rec


@app.get("/health")
def health():
    return {"status": "ok", "service": "library-search"}


@app.get("/api/sources")
def list_sources():
    """Liệt kê các nguồn dữ liệu đã load."""
    sources = _load_sources()
    return {
        "data_dir": DATA_DIR,
        "sources": [
            {"id": sid, "name": data["name"], "rows": len(data["df"])}
            for sid, data in sources.items()
        ],
    }


def _all_terms(text: pd.Series, terms: list[str]) -> pd.Series:
    mask = pd.Series(True, index=text.index)
    for t in terms:
        mask &= text.str.contains(t, na=False, regex=False)
    return mask


def _title_score(title: str, query: str, terms: list[str]) -> int:
    """Nhan đề khớp càng sát thì càng lên trước; khớp ở tóm tắt, chủ đề xếp sau."""
    if not title:
        return -1
    whole = " ".join(re.sub(r"[^\w]+", " ", title).split())
    whole = f" {re.sub(r'^(giáo trình|giao trinh|bài giảng|bai giang) ', '', whole)} "  # «Giáo trình X» ngang hàng với «X»
    phrase = re.sub(r"^(giáo trình|giao trinh|bài giảng|bai giang) ", "", " ".join(re.sub(r"[^\w]+", " ", query).split()))
    if phrase and whole.startswith(f" {phrase} "):
        return 5
    if phrase and f" {phrase} " in whole:
        return 4
    n = sum(f" {t} " in whole for t in terms)
    if n == len(terms):
        return 3
    return 2 if all(t in title for t in terms) else 1 if n * 2 >= len(terms) and n else 0


@app.get("/api/search")
def search(
    q: str = Query(..., min_length=1),
    source: str | None = Query(None, description="Lọc theo source_id"),
    limit: int = Query(100, ge=1, le=500),
):
    """
    Tìm kiếm trong tất cả cột của các file.
    """
    sources = _load_sources()
    if not sources:
        raise HTTPException(
            status_code=503,
            detail=f"Chưa load được nguồn nào. Kiểm tra LIBRARY_DATA_DIR: {DATA_DIR}",
        )
    q_lower = _normalize_text(q)
    if not q_lower:
        return {"query": q, "total": 0, "results": []}

    # Tìm kiếm: chuẩn hóa Unicode, escape ký tự đặc biệt regex
    # Nhiều từ khóa: tách theo khoảng trắng, bản ghi phải chứa TẤT CẢ từ (mỗi từ có thể ở cột khác nhau)
    terms = [t for t in q_lower.split() if len(t) >= 1]
    if not terms:
        return {"query": q, "total": 0, "results": [], "per_source": []}
    no_accent = _fold(q) == q_lower  # gõ không dấu: tìm cả trên nhan đề, tác giả, chủ đề đã bỏ dấu

    # Quét MỌI nguồn (không thoát sớm) để đếm đầy đủ theo nhóm/tab.
    # Mỗi nhóm giữ tối đa PER_CATEGORY_CAP bản ghi để tab nào cũng có nội dung.
    per_source: list[dict] = []
    cat_counts: dict[str, int] = {}
    cat_hits: dict[str, list[tuple]] = {}

    for sid, data in sources.items():
        if source and sid != source:
            continue
        df = data["df"]
        name = data["name"]
        blob = data["blob"]  # chuỗi tìm kiếm đã chuẩn hóa/dòng (precompute lúc load)
        cat = data.get("category", "Khác")
        # Mỗi từ phải xuất hiện trong blob của dòng (AND across terms, bất kỳ cột nào).
        mask = _all_terms(blob, terms)
        if no_accent:
            mask |= _all_terms(data["meta_fold"], terms)
        n_hits = int(mask.sum())
        if n_hits == 0:
            continue
        cat_counts[cat] = cat_counts.get(cat, 0) + n_hits
        per_source.append({"_source_id": sid, "_source_name": name, "category": cat, "count": n_hits})
        titles = data["title_fold" if no_accent else "title"][mask]
        ranked = pd.DataFrame({"score": titles.map(lambda t: _title_score(t, q_lower, terms)), "year": data["year"][mask]})
        ranked = ranked.sort_values(["score", "year"], ascending=False, kind="stable").head(PER_CATEGORY_CAP)
        cat_hits.setdefault(cat, []).extend((-sc, -y, sid, i) for i, sc, y in ranked.itertuples())

    cat_records: dict[str, list[dict]] = {}
    for cat, found in cat_hits.items():
        found.sort(key=lambda h: h[:2])
        for _, _, sid, i in found[:PER_CATEGORY_CAP]:
            rec = _row_to_record(sid, sources[sid]["name"], sources[sid]["df"].loc[i])
            rec["_category"] = cat
            cat_records.setdefault(cat, []).append(rec)

    # Gộp kết quả theo thứ tự nhóm; đếm nhóm để dựng tab.
    results: list[dict] = []
    per_category: list[dict] = []
    for cat in CATEGORY_ORDER:
        if cat_counts.get(cat):
            results.extend(cat_records.get(cat, []))
            per_category.append({"category": cat, "count": cat_counts[cat]})
    total = sum(cat_counts.values())

    return {
        "query": q,
        "total": total,               # tổng số bản ghi khớp (tất cả nhóm)
        "returned": len(results),     # số bản ghi thực trả về (đã cap theo nhóm)
        "results": results,
        "per_category": per_category,  # [{category, count}] để dựng tab
        "per_source": per_source,
    }


class SearchBody(BaseModel):
    q: str
    source: str | None = None
    limit: int = 100


@app.post("/api/search")
def search_post(body: SearchBody):
    return search(q=body.q, source=body.source, limit=min(body.limit, 500))


class ExternalBody(BaseModel):
    q: str
    year_from: int | None = None
    year_to: int | None = None
    oa_only: bool = False
    sources: list[str] | None = None
    sort: str = "relevance"
    limit: int = 25


@app.get("/api/external/sources")
def external_sources():
    """Các nguồn bài báo bên ngoài đang bật."""
    import external
    return {"sources": external.available_sources()}


@app.post("/api/external/search")
def external_search(body: ExternalBody):
    """Tìm bài báo khoa học trên nguồn mở bên ngoài (OpenAlex, Crossref, arXiv, Europe PMC…)."""
    import external
    q = (body.q or "").strip()
    if len(q) < 2:
        raise HTTPException(status_code=400, detail="Nhập ít nhất 2 ký tự")
    if not _ext_limiter_ok():
        raise HTTPException(status_code=429, detail="Hệ thống đang nhận nhiều lượt tìm, vui lòng thử lại sau ít phút")
    yf = body.year_from if body.year_from and 1900 <= body.year_from <= 2100 else None
    yt = body.year_to if body.year_to and 1900 <= body.year_to <= 2100 else None
    sort = body.sort if body.sort in ("relevance", "year", "citations") else "relevance"
    return external.search(q, yf, yt, body.oa_only, body.sources, sort, body.limit)


class OerBody(BaseModel):
    q: str
    year_from: int | None = None
    year_to: int | None = None
    pdf_only: bool = False
    sources: list[str] | None = None
    sort: str = "relevance"
    limit: int = 25


@app.get("/api/oer/sources")
def oer_sources():
    """Các nguồn học liệu mở (sách, giáo trình) đang bật."""
    import oer
    return {"sources": oer.available_sources()}


@app.post("/api/oer/search")
def oer_search(body: OerBody):
    """Tìm sách / giáo trình mở bên ngoài (OpenStax, Open Library, OpenAlex)."""
    import oer
    q = (body.q or "").strip()
    if len(q) < 2:
        raise HTTPException(status_code=400, detail="Nhập ít nhất 2 ký tự")
    if not _ext_limiter_ok():
        raise HTTPException(status_code=429, detail="Hệ thống đang nhận nhiều lượt tìm, vui lòng thử lại sau ít phút")
    yf = body.year_from if body.year_from and 1900 <= body.year_from <= 2100 else None
    yt = body.year_to if body.year_to and 1900 <= body.year_to <= 2100 else None
    sort = body.sort if body.sort in ("relevance", "year") else "relevance"
    return oer.search(q, yf, yt, body.pdf_only, body.sources, sort, body.limit)


_ext_calls: list[float] = []


def _ext_limiter_ok(per_minute: int = 30) -> bool:
    """Giới hạn chung toàn dịch vụ (khách không đăng nhập nên không giới hạn theo người được)."""
    import time as _t
    now = _t.time()
    while _ext_calls and now - _ext_calls[0] > 60:
        _ext_calls.pop(0)
    if len(_ext_calls) >= per_minute:
        return False
    _ext_calls.append(now)
    return True


@app.get("/api/suggest")
def suggest(
    q: str = Query(..., min_length=1),
    limit: int = Query(15, ge=1, le=30),
):
    """Gợi ý từ khóa từ dữ liệu thật (tên sách, tác giả, chủ đề)."""
    _load_sources()
    if not _suggestion_terms:
        return {"suggestions": []}
    q_norm = _normalize_text(q)
    if not q_norm:
        return {"suggestions": []}
    k = 1 if _fold(q) == q_norm else 0
    first, rest = [], []
    for term, keys in zip(_suggestion_terms, _suggestion_keys):
        if keys[k].startswith(q_norm):
            first.append(term)
            if len(first) >= limit:
                break
        elif len(rest) < limit and q_norm in keys[k]:
            rest.append(term)
    return {"suggestions": (first + rest)[:limit]}


@app.get("/api/related")
def related(
    source_id: str = Query(..., description="Nguồn của bản ghi gốc"),
    author: str = Query(""),
    subject: str = Query(""),
    title: str = Query("", description="Nhan đề/tên sách để loại trừ bản ghi trùng"),
    limit: int = Query(8, ge=1, le=20),
):
    """Gợi ý sách liên quan: cùng tác giả hoặc cùng chủ đề, bỏ qua bản ghi trùng title."""
    sources = _load_sources()
    if source_id not in sources:
        return {"results": []}
    title_key = _name_key(title)
    # Tác giả: khớp cả họ tên, không khớp riêng họ (nếu không, mọi người họ Nguyễn đều thành «cùng tác giả»)
    authors = [a for a in (_name_key(x) for x in re.split(r"[;/\"]", author or "")) if " " in a][:3]
    subjects = [x for x in dict.fromkeys(_name_key(x) for x in re.split(r"[;,/\"]", subject or "")) if len(x) >= 4][:4]
    if not authors and not subjects:
        return {"results": []}
    found: list[tuple] = []
    for sid, data in sources.items():
        score = pd.Series(0, index=data["df"].index)
        for a in authors:
            score += 3 * data["author_key"].str.contains(a, na=False, regex=False)
        for x in subjects:
            score += data["subject_key"].str.contains(x, na=False, regex=False)
        top = pd.DataFrame({"score": score, "year": data["year"]})[score > 0]
        top = top.sort_values(["score", "year"], ascending=False, kind="stable").head(limit * 3)
        found.extend((-sc, -y, sid, i) for i, sc, y in top.itertuples())
    found.sort(key=lambda h: h[:2])
    results: list[dict] = []
    seen = {title_key}
    for _, _, sid, i in found:
        key = _name_key(str(sources[sid]["df"].loc[i].get("Nhan đề", "")))
        if not key or key in seen:
            continue
        seen.add(key)
        results.append(_row_to_record(sid, sources[sid]["name"], sources[sid]["df"].loc[i]))
        if len(results) >= limit:
            break
    return {"results": results}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
