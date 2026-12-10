import csv
import io
import json
import os
import re
import sqlite3
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from site_config import get_site_config

DEFAULT_DB = Path(__file__).resolve().parent / "data" / "syllabus.db"
USER_AGENT = "SeminarySyllabusPortal/2.0 (+https://github.com/open-seminary-syllabus)"


def normalize_isbn(raw: str) -> str:
    digits = re.sub(r"[^0-9Xx]", "", str(raw or "")).upper()
    if len(digits) in (10, 13):
        return digits
    m = re.search(r"(97[89]\d{10}|\d{9}[0-9X])", digits)
    return m.group(1) if m else ""


def normalize_title_key(title: str) -> str:
    t = re.sub(r"[^\w\u4e00-\u9fff]+", " ", str(title or "").lower()).strip()
    return re.sub(r"\s+", " ", t)


def _sim_score(q_title: str, cand_title: str) -> float:
    try:
        from bib_extract import _title_similarity
        return float(_title_similarity(q_title, cand_title))
    except Exception:
        a = set(normalize_title_key(q_title).split())
        b = set(normalize_title_key(cand_title).split())
        if not a or not b:
            return 0.0
        return len(a & b) / max(len(a), len(b))


def _http_get_text(url: str, headers: dict | None = None, timeout: int = 12) -> str:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


# ---------------------------------------------------------------------------
# Adapter 1: Local SQLite Catalog CSV/TSV Snapshot (Zero-OPAC / Offline Mode)
# ---------------------------------------------------------------------------
def import_local_catalog_csv(db_path, raw_bytes: bytes, replace_existing: bool = True) -> dict:
    db_file = Path(db_path or os.getenv("SYLLABUS_DB_PATH") or DEFAULT_DB)
    text = raw_bytes.decode("utf-8-sig", errors="replace")
    sample = text[:4096]
    delimiter = "\t" if sample.count("\t") > sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("CSV file has no header row.")

    col_map = {}
    for col in reader.fieldnames:
        k = re.sub(r"[^a-z0-9]", "", col.lower())
        if k in ("title", "booktitle", "maintitle", "书名", "書名", "judul"):
            col_map["title"] = col
        elif k in ("author", "authors", "creator", "作者", "pengarang"):
            col_map["author"] = col
        elif k in ("isbn", "isbn13", "isbn10", "issn"):
            col_map["isbn"] = col
        elif k in ("callnumber", "callno", "classnumber", "shelfmark", "索书号", "索書號"):
            col_map["call_number"] = col
        elif k in ("location", "branch", "collection", "馆藏地", "館藏地"):
            col_map["location"] = col
        elif k in ("publisher", "imprint", "出版社"):
            col_map["publisher"] = col
        elif k in ("year", "pubyear", "date", "出版年"):
            col_map["year"] = col
        elif k in ("status", "itemstatus", "availability", "状态", "狀態"):
            col_map["item_status"] = col
        elif k in ("url", "opacurl", "link"):
            col_map["opac_url"] = col

    if "title" not in col_map and "isbn" not in col_map:
        raise ValueError("CSV must contain at least a 'title' or 'isbn' column.")

    rows_to_insert = []
    for row in reader:
        title = (row.get(col_map.get("title", ""), "") or "").strip()
        isbn_raw = (row.get(col_map.get("isbn", ""), "") or "").strip()
        if not title and not isbn_raw:
            continue
        rows_to_insert.append((
            isbn_raw,
            normalize_isbn(isbn_raw),
            title,
            normalize_title_key(title),
            (row.get(col_map.get("author", ""), "") or "").strip(),
            (row.get(col_map.get("publisher", ""), "") or "").strip(),
            (row.get(col_map.get("year", ""), "") or "").strip(),
            (row.get(col_map.get("call_number", ""), "") or "").strip(),
            (row.get(col_map.get("location", ""), "") or "").strip(),
            (row.get(col_map.get("item_status", ""), "") or "Available").strip() or "Available",
            (row.get(col_map.get("opac_url", ""), "") or "").strip(),
        ))

    conn = sqlite3.connect(str(db_file), timeout=30)
    try:
        if replace_existing:
            conn.execute("DELETE FROM local_catalog_items")
        conn.executemany(
            """INSERT INTO local_catalog_items
               (isbn, isbn_norm, title, title_norm, author, publisher, year, call_number, location, item_status, opac_url)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            rows_to_insert,
        )
        conn.commit()
        total = conn.execute("SELECT COUNT(*) FROM local_catalog_items").fetchone()[0]
    finally:
        conn.close()
    return {"imported": len(rows_to_insert), "total": total}


def _lookup_local_csv(item: dict, db_path=None, include_candidates: bool = False) -> dict:
    db_file = Path(db_path or os.getenv("SYLLABUS_DB_PATH") or DEFAULT_DB)
    if not db_file.exists():
        return {"koha_status": "not_found", "call_number": "", "item_status": "", "koha_url": ""}

    isbn_q = normalize_isbn(item.get("isbn", ""))
    title_q = str(item.get("title") or "").strip()
    title_norm_q = normalize_title_key(title_q)

    conn = sqlite3.connect(str(db_file), timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        candidates = []
        if isbn_q:
            rows = conn.execute(
                "SELECT * FROM local_catalog_items WHERE isbn_norm = ? LIMIT 8",
                (isbn_q,),
            ).fetchall()
            for r in rows:
                candidates.append((1.0, dict(r)))

        if not candidates and title_norm_q:
            tokens = [tok for tok in title_norm_q.split() if len(tok) >= 2][:4]
            if tokens:
                like_clauses = " AND ".join(["title_norm LIKE ?"] * len(tokens))
                params = [f"%{tok}%" for tok in tokens]
                rows = conn.execute(
                    f"SELECT * FROM local_catalog_items WHERE {like_clauses} LIMIT 30",
                    params,
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM local_catalog_items WHERE title_norm LIKE ? LIMIT 30",
                    (f"%{title_norm_q}%",),
                ).fetchall()
            for r in rows:
                d = dict(r)
                sc = _sim_score(title_q, d.get("title", ""))
                if sc >= 0.58:
                    candidates.append((sc, d))
            candidates.sort(key=lambda x: x[0], reverse=True)
    finally:
        conn.close()

    if not candidates:
        return {"koha_status": "not_found", "call_number": "", "item_status": "", "koha_url": ""}

    best_sc, best = candidates[0]
    cn = best.get("call_number") or ""
    loc = best.get("location") or ""
    full_cn = f"{cn} ({loc})".strip() if (cn and loc) else (cn or loc)
    out = {
        "koha_status": "in_koha",
        "call_number": full_cn,
        "item_status": best.get("item_status") or "Available",
        "koha_url": best.get("opac_url") or "",
        "matched_title": best.get("title") or "",
    }
    if include_candidates:
        out["koha_candidates"] = [
            {
                "title": c.get("title", ""),
                "author": c.get("author", ""),
                "call_number": c.get("call_number", ""),
                "item_status": c.get("item_status", ""),
                "url": c.get("opac_url", ""),
                "score": round(sc, 3),
            }
            for sc, c in candidates[:6]
        ]
    return out


# ---------------------------------------------------------------------------
# Adapter 2: Standard SRU 1.2 / Z39.50 Web Gateway (Evergreen, FOLIO, Alma...)
# ---------------------------------------------------------------------------
def _parse_sru_xml(xml_text: str) -> list[dict]:
    records = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return records

    for rec_el in root.iter():
        if not rec_el.tag.endswith("recordData"):
            continue
        title_parts = []
        author = ""
        isbn = ""
        call_no = ""

        # Check MARCXML datafields (245 title, 100/700 author, 020 isbn, 050/090/852 call number)
        for df in rec_el.iter():
            if df.tag.endswith("datafield"):
                tag = df.attrib.get("tag", "")
                subs = {}
                for sf in df:
                    if sf.tag.endswith("subfield") and sf.text:
                        code = sf.attrib.get("code", "")
                        subs.setdefault(code, []).append(sf.text.strip())
                if tag == "245":
                    title_parts.extend(subs.get("a", []) + subs.get("b", []))
                elif tag in ("100", "110", "111") and not author:
                    author = " ".join(subs.get("a", []))
                elif tag == "020" and not isbn:
                    isbn = normalize_isbn(" ".join(subs.get("a", [])))
                elif tag in ("050", "090", "082", "852") and not call_no:
                    cn_a = " ".join(subs.get("a", []) + subs.get("h", []))
                    cn_b = " ".join(subs.get("b", []) + subs.get("i", []))
                    call_no = f"{cn_a} {cn_b}".strip()

        # Fallback: Dublin Core elements (dc:title, dc:creator, dc:identifier)
        if not title_parts:
            for el in rec_el.iter():
                local = el.tag.split("}")[-1].lower()
                txt = (el.text or "").strip()
                if not txt:
                    continue
                if local == "title":
                    title_parts.append(txt)
                elif local == "creator" and not author:
                    author = txt
                elif local == "identifier" and not isbn:
                    cand_isbn = normalize_isbn(txt)
                    if cand_isbn:
                        isbn = cand_isbn

        full_title = " ".join(title_parts).strip(" /:")
        if full_title:
            records.append({
                "title": full_title,
                "author": author,
                "isbn": isbn,
                "call_number": call_no,
            })
    return records


def _lookup_sru(item: dict, base_url: str, include_candidates: bool = False) -> dict:
    if not base_url:
        return {"koha_status": "not_found", "call_number": "", "item_status": "", "koha_url": ""}
    isbn_q = normalize_isbn(item.get("isbn", ""))
    title_q = str(item.get("title") or "").strip()
    cql_queries = []
    if isbn_q:
        cql_queries.append(f'bath.isbn="{isbn_q}" or dc.identifier="{isbn_q}"')
    if title_q:
        safe_t = re.sub(r'["\\]', " ", title_q).strip()
        if safe_t:
            cql_queries.append(f'dc.title all "{safe_t}"')

    matched = []
    for cql in cql_queries:
        params = urllib.parse.urlencode({
            "version": "1.2",
            "operation": "searchRetrieve",
            "query": cql,
            "maximumRecords": "6",
            "recordSchema": "marcxml",
        })
        sep = "&" if "?" in base_url else "?"
        try:
            xml_body = _http_get_text(f"{base_url}{sep}{params}", timeout=12)
        except Exception:
            continue
        recs = _parse_sru_xml(xml_body)
        for r in recs:
            sc = 1.0 if (isbn_q and r.get("isbn") == isbn_q) else _sim_score(title_q, r.get("title", ""))
            if sc >= 0.60 or (isbn_q and len(recs) == 1):
                matched.append((max(sc, 0.85 if isbn_q else sc), r))
        if matched:
            break

    if not matched:
        return {"koha_status": "not_found", "call_number": "", "item_status": "", "koha_url": base_url}

    matched.sort(key=lambda x: x[0], reverse=True)
    best_sc, best = matched[0]
    q_enc = urllib.parse.quote(isbn_q or title_q)
    out = {
        "koha_status": "in_koha",
        "call_number": best.get("call_number") or "",
        "item_status": "Catalog Record",
        "koha_url": f"{base_url}?version=1.2&operation=searchRetrieve&query={q_enc}",
        "matched_title": best.get("title") or "",
    }
    if include_candidates:
        out["koha_candidates"] = [
            {
                "title": r.get("title", ""),
                "author": r.get("author", ""),
                "call_number": r.get("call_number", ""),
                "item_status": "SRU Match",
                "url": out["koha_url"],
                "score": round(sc, 3),
            }
            for sc, r in matched[:6]
        ]
    return out


# ---------------------------------------------------------------------------
# Adapter 3: Koha REST API v1 (/api/v1/biblios)
# ---------------------------------------------------------------------------
def _lookup_koha_rest(item: dict, base_url: str, include_candidates: bool = False) -> dict:
    if not base_url:
        return {"koha_status": "not_found", "call_number": "", "item_status": "", "koha_url": ""}
    isbn_q = normalize_isbn(item.get("isbn", ""))
    title_q = str(item.get("title") or "").strip()
    headers = {"Accept": "application/json"}
    api_token = (os.getenv("KOHA_API_TOKEN") or "").strip()
    if api_token:
        headers["Authorization"] = f"Bearer {api_token}"

    queries = []
    if isbn_q:
        queries.append(json.dumps({"isbn": {"-like": f"%{isbn_q}%"}}))
    if title_q:
        queries.append(json.dumps({"title": {"-like": f"%{title_q}%"}}))

    hits = []
    for q_json in queries:
        qs = urllib.parse.urlencode({"q": q_json, "_per_page": "8"})
        try:
            body = _http_get_text(f"{base_url}/api/v1/biblios?{qs}", headers=headers, timeout=12)
            arr = json.loads(body)
        except Exception:
            continue
        if isinstance(arr, list):
            for rec in arr:
                r_title = str(rec.get("title") or "").strip()
                sc = 1.0 if isbn_q else _sim_score(title_q, r_title)
                if sc >= 0.60:
                    hits.append((sc, rec))
        if hits:
            break

    if not hits:
        return {"koha_status": "not_found", "call_number": "", "item_status": "", "koha_url": base_url}

    hits.sort(key=lambda x: x[0], reverse=True)
    best_sc, best = hits[0]
    bib_id = best.get("biblio_id") or best.get("id") or ""
    call_no = ""
    if bib_id:
        try:
            items_body = _http_get_text(f"{base_url}/api/v1/biblios/{bib_id}/items?_per_page=5", headers=headers, timeout=8)
            items_arr = json.loads(items_body)
            if isinstance(items_arr, list):
                cns = [str(it.get("callnumber") or "").strip() for it in items_arr if it.get("callnumber")]
                call_no = "; ".join(dict.fromkeys(cns))
        except Exception:
            pass

    detail_url = f"{base_url}/cgi-bin/koha/opac-detail.pl?biblionumber={bib_id}" if bib_id else base_url
    out = {
        "koha_status": "in_koha",
        "call_number": call_no,
        "item_status": "Available" if call_no else "Catalog Record",
        "koha_url": detail_url,
        "matched_title": str(best.get("title") or ""),
    }
    if include_candidates:
        out["koha_candidates"] = [
            {
                "title": str(r.get("title") or ""),
                "author": str(r.get("author") or ""),
                "call_number": call_no if r is best else "",
                "item_status": "Koha REST",
                "url": f"{base_url}/cgi-bin/koha/opac-detail.pl?biblionumber={r.get('biblio_id', '')}",
                "score": round(sc, 3),
            }
            for sc, r in hits[:6]
        ]
    return out


# ---------------------------------------------------------------------------
# Free Zero-AI OpenLibrary ISBN Recovery Fallback (Catalog-First Pass 2)
# ---------------------------------------------------------------------------
def _enrich_isbn_via_openlibrary(title: str, author: str = "") -> str:
    t = str(title or "").strip()
    if len(t) < 4:
        return ""
    params = {"title": t, "limit": "3", "fields": "title,isbn"}
    if author:
        params["author"] = str(author).strip()
    url = "https://openlibrary.org/search.json?" + urllib.parse.urlencode(params)
    try:
        data = json.loads(_http_get_text(url, timeout=8))
    except Exception:
        return ""
    for doc in (data.get("docs") or [])[:3]:
        if _sim_score(t, doc.get("title", "")) >= 0.72:
            for raw_isbn in (doc.get("isbn") or []):
                norm = normalize_isbn(raw_isbn)
                if len(norm) == 13:
                    return norm
            for raw_isbn in (doc.get("isbn") or []):
                norm = normalize_isbn(raw_isbn)
                if norm:
                    return norm
    return ""


# ---------------------------------------------------------------------------
# Unified Entrypoint for All Non-Koha-OPAC Modes
# ---------------------------------------------------------------------------
def lookup_item_via_adapter(item: dict, mode: str | None = None, include_candidates: bool = False, db_path=None) -> dict:
    cfg = get_site_config(db_path)
    active_mode = (mode or cfg.get("ils_mode") or "koha_opac").strip()
    opac_url = (cfg.get("opac_url") or "").strip().rstrip("/")

    if active_mode in ("ai_only", "no_opac"):
        return {
            "koha_status": "not_checked",
            "call_number": "",
            "item_status": "No OPAC Configured",
            "koha_url": "",
        }

    def _dispatch(probe_item: dict) -> dict:
        if active_mode == "local_csv":
            return _lookup_local_csv(probe_item, db_path=db_path, include_candidates=include_candidates)
        if active_mode == "sru":
            return _lookup_sru(probe_item, base_url=opac_url, include_candidates=include_candidates)
        if active_mode == "koha_rest":
            return _lookup_koha_rest(probe_item, base_url=opac_url, include_candidates=include_candidates)
        return {"koha_status": "not_found", "call_number": "", "item_status": "", "koha_url": opac_url}

    # Pass 1: Catalog-First direct lookup
    res = _dispatch(item)
    if res.get("koha_status") == "in_koha":
        return res

    # Pass 2: If no ISBN was present, recover ISBN via free OpenLibrary API and re-check local catalog
    if not normalize_isbn(item.get("isbn", "")) and item.get("title"):
        recovered_isbn = _enrich_isbn_via_openlibrary(item.get("title", ""), item.get("author", ""))
        if recovered_isbn:
            probe = dict(item)
            probe["isbn"] = recovered_isbn
            res2 = _dispatch(probe)
            if res2.get("koha_status") == "in_koha":
                res2["recovered_isbn"] = recovered_isbn
                return res2

    return res
