import io
import os
import re
import sqlite3
import zipfile
import xml.etree.ElementTree as ET

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

HONORIFIC_RE = re.compile(
    r"\b(?:Rev|Dr|Prof|Ps|Pr|Pd|Pdt|Pendeta|Pastor|Mr|Mrs|Ms|Mdm|Miss)\b\.?\s*",
    re.I,
)
CJK_TITLE_SUFFIX_RE = re.compile(r"(?:博士|牧师|牧師|传道|傳道|老师|老師|教授)$")
PLACEHOLDER_RE = re.compile(r"^(?:tba|tbc|tbd|pending|n/?a|none|nil|unknown|待定|未定|待公布|待公佈|-+|_+)$", re.I)

PROG_CODES = (
    "GradDipCS", "GradDipCM",
    "CertCM", "CertIS",
    "DipCM", "DipTh", "DipIS",
    "BCM", "BTh", "BD", "BIS",
    "MDiv", "MTh", "MMin", "MCS", "MCM", "MA",
    "DMin", "PhD",
)

BAD_INITIALS = {
    "PDF", "DOC", "DOCX", "TXT", "ZIP", "CSV", "XLSX",
    "TEE", "STM", "NEW", "OLD", "EDIT", "FINAL", "DRAFT", "REV", "VER",
    "SEM", "BM", "EN", "ZH", "CN", "MY", "S1", "S2",
}


def _get_db_path() -> str:
    try:
        import app as _app
        p = getattr(_app, "DB_PATH", "")
        if p and os.path.exists(p):
            return p
    except Exception:
        pass
    for cand in ("syllabus.db", "data/syllabus.db", "instance/syllabus.db"):
        if os.path.exists(cand):
            return cand
    return ""


def _load_db_lecturer_index():
    """Read-only lookup of canonical lecturer names, aliases, and historical initials."""
    canonical = []
    alias_to_canon = {}
    name_to_code = {}
    code_to_name = {}
    db_path = _get_db_path()
    if not db_path:
        return canonical, alias_to_canon, name_to_code, code_to_name
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

        if "common_lecturers" in tables:
            for r in conn.execute("SELECT name FROM common_lecturers").fetchall():
                nm = (r[0] or "").strip()
                if nm:
                    canonical.append(nm)
                    alias_to_canon[nm.lower()] = nm

        if "lecturer_aliases" in tables:
            cols = [c[1] for c in conn.execute("PRAGMA table_info(lecturer_aliases)").fetchall()]
            if "canonical_name" in cols and "alias_name" in cols:
                for r in conn.execute("SELECT canonical_name, alias_name FROM lecturer_aliases").fetchall():
                    cn, al = (r[0] or "").strip(), (r[1] or "").strip()
                    if cn and al:
                        alias_to_canon[al.lower()] = cn
                        alias_to_canon[cn.lower()] = cn

        if "courses" in tables:
            rows = conn.execute(
                "SELECT instructor, instructor_code FROM courses "
                "WHERE COALESCE(deleted_at,'')='' AND TRIM(COALESCE(instructor,''))!=''"
            ).fetchall()
            for r in rows:
                ins = (r["instructor"] or "").strip()
                ic = (r["instructor_code"] or "").strip().upper()
                if ins:
                    if ins.lower() not in alias_to_canon:
                        alias_to_canon[ins.lower()] = ins
                    if ins not in canonical:
                        canonical.append(ins)
                    if ic and re.fullmatch(r"[A-Z]{2,6}", ic) and ic not in BAD_INITIALS:
                        name_to_code.setdefault(ins.lower(), ic)
                        code_to_name.setdefault(ic, ins)
        conn.close()
    except Exception:
        pass
    return canonical, alias_to_canon, name_to_code, code_to_name


def _clean_lecturer_name(raw: str) -> str:
    s = re.sub(r"[\r\n\t]+", " ", raw or "").strip()
    # Strip email / parenthetical notes
    s = re.sub(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", "", s).strip()
    s = re.sub(r"\([^)]*\)", "", s).strip()
    s = re.sub(r"^[,;:/\-]+|[,;:/\-]+$", "", s).strip()
    s = HONORIFIC_RE.sub("", s).strip()
    s = CJK_TITLE_SUFFIX_RE.sub("", s).strip()
    s = re.sub(r"\s+", " ", s).strip()
    if not s or PLACEHOLDER_RE.match(s) or len(s) > 80:
        return ""
    return s


def _extract_initials_from_filename(filename: str) -> str:
    stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", filename or "").strip()
    stem = re.sub(r"(?:[_\-\s]+(?:v\d+|ver\d+|final|rev\d*|draft)|\s*\(\d+\))+$", "", stem, flags=re.I).strip()
    m = re.search(r"(?:[_\-\s]|^)([A-Z]{2,5})$", stem)
    if m:
        code = m.group(1).upper()
        if code not in BAD_INITIALS:
            return code
    return ""


def _resolve_lecturer(raw_lecturer: str, raw_code: str, filename: str):
    canonical, alias_to_canon, name_to_code, code_to_name = _load_db_lecturer_index()
    cleaned = _clean_lecturer_name(raw_lecturer)
    code = (raw_code or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2,6}", code) or code in BAD_INITIALS:
        code = _extract_initials_from_filename(filename)

    matched_name = ""
    if cleaned:
        low = cleaned.lower()
        if low in alias_to_canon:
            matched_name = alias_to_canon[low]
        else:
            for k, v in alias_to_canon.items():
                if len(k) >= 3 and (k in low or low in k):
                    matched_name = v
                    break
        if not matched_name:
            matched_name = cleaned

    if not matched_name and code and code in code_to_name:
        matched_name = code_to_name[code]

    if matched_name and not code:
        code = name_to_code.get(matched_name.lower(), "")

    return matched_name, code


def _clean_course_title(raw: str) -> str:
    s = re.sub(r"[\r\n\t]+", " ", raw or "").strip()
    s = re.sub(r"\s*\(\s*\d+(?:\.\d+)?\s*(?:credit\s*hours?|credits?|cr\.?|学分|學分|jam\s*kredit)\s*\)\s*$", "", s, flags=re.I)
    s = re.sub(r"^[:：\-–—]+|[:：\-–—]+$", "", s).strip()
    s = re.sub(r"\s+", " ", s).strip()
    if PLACEHOLDER_RE.match(s):
        return ""
    return s


def _split_code_and_title(raw: str):
    s = re.sub(r"[\r\n\t]+", " ", raw or "").strip()
    if not s:
        return "", ""
    m_only = re.fullmatch(r"([A-Za-z]{2,5}\s*-?\s*\d{3,5}[A-Za-z]?)", s)
    if m_only:
        return re.sub(r"\s+", " ", m_only.group(1)).strip().upper(), ""
    m = re.match(
        r"^([A-Za-z]{2,5}\s*-?\s*\d{3,5}[A-Za-z]?)(?![A-Za-z0-9])(?:\s*[:：\-–—/_]+\s*|\s+|(?=[\u4e00-\u9fff]))(.+)$",
        s,
    )
    if m:
        code = re.sub(r"\s+", " ", m.group(1)).strip().upper()
        title = m.group(2).strip(" -–—:：/_")
        if len(title) <= 1 or title.isdigit():
            title = ""
        return code, title
    return "", s


def _extract_docx_xml_pairs(data: bytes):
    """Deterministic OpenXML parser for word/document.xml & word/header*.xml (<w:tbl>/<w:tr>/<w:tc>)."""
    pairs = []
    all_lines = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except Exception:
        return pairs, all_lines

    xml_names = []
    if "word/document.xml" in zf.namelist():
        xml_names.append("word/document.xml")
    xml_names.extend(sorted(n for n in zf.namelist() if re.fullmatch(r"word/header\d+\.xml", n)))

    for xname in xml_names:
        try:
            root = ET.fromstring(zf.read(xname))
        except Exception:
            continue

        # Extract table rows with w:gridSpan awareness
        for tbl in root.iter(f"{W_NS}tbl"):
            for tr in tbl.findall(f"{W_NS}tr"):
                row_cells = []
                for tc in tr.findall(f"{W_NS}tc"):
                    paras = []
                    for p in tc.findall(f".//{W_NS}p"):
                        t_join = "".join(t.text or "" for t in p.iter(f"{W_NS}t")).strip()
                        if t_join:
                            paras.append(t_join)
                    cell_txt = " ".join(paras).strip()
                    span = 1
                    tc_pr = tc.find(f"{W_NS}tcPr")
                    if tc_pr is not None:
                        gs = tc_pr.find(f"{W_NS}gridSpan")
                        if gs is not None:
                            try:
                                span = max(1, int(gs.attrib.get(f"{W_NS}val", "1")))
                            except ValueError:
                                span = 1
                    row_cells.append((cell_txt, span))
                    if cell_txt:
                        all_lines.append(cell_txt)

                texts = [c[0] for c in row_cells]
                if len(texts) == 2 and texts[0] and texts[1]:
                    pairs.append((texts[0], texts[1]))
                elif len(texts) == 4:
                    if texts[0] and texts[1]:
                        pairs.append((texts[0], texts[1]))
                    if texts[2] and texts[3]:
                        pairs.append((texts[2], texts[3]))
                elif len(texts) >= 3:
                    for idx in range(0, len(texts) - 1, 2):
                        if texts[idx] and texts[idx + 1]:
                            pairs.append((texts[idx], texts[idx + 1]))
                elif len(texts) == 1 and (":" in texts[0] or "：" in texts[0]):
                    k, v = re.split(r"[:：]", texts[0], maxsplit=1)
                    if k.strip() and v.strip():
                        pairs.append((k.strip(), v.strip()))

        # Also collect top non-table paragraphs (e.g. title banner above table)
        body = root.find(f"{W_NS}body")
        if body is not None:
            for child in list(body)[:25]:
                if child.tag == f"{W_NS}p":
                    t_join = "".join(t.text or "" for t in child.iter(f"{W_NS}t")).strip()
                    if t_join:
                        all_lines.append(t_join)

    return pairs, all_lines


def _extract_pdf_or_text_lines(filename: str, data: bytes):
    lines = []
    low = (filename or "").lower()
    if low.endswith(".pdf"):
        try:
            import pypdf
            reader = pypdf.PdfReader(io.BytesIO(data))
            for page in reader.pages[:3]:
                txt = page.extract_text() or ""
                lines.extend(ln.strip() for ln in txt.splitlines() if ln.strip())
        except Exception:
            pass
    if not lines:
        try:
            txt = data.decode("utf-8", errors="ignore")
            lines = [ln.strip() for ln in txt.splitlines() if ln.strip()][:80]
        except Exception:
            pass
    pairs = []
    for ln in lines[:60]:
        if ":" in ln or "：" in ln:
            k, v = re.split(r"[:：]", ln, maxsplit=1)
            if 2 <= len(k.strip()) <= 45 and v.strip():
                pairs.append((k.strip(), v.strip()))
    return pairs, lines


def _infer_dept(explicit_dept: str, blob: str) -> str:
    d = (explicit_dept or "").strip().lower()
    if d in {"registry", "postgrad", "tee_en", "tee_zh", "tee_ms"}:
        return d
    if re.search(r"(?:tee[\s_\-]*zh|中文延伸|華文延伸|华文延伸|延伸部.*(?:华文|華文|中文))", blob, re.I):
        return "tee_zh"
    if re.search(r"(?:tee[\s_\-]*ms|bahasa\s*melayu|pengajian\s*teologi\s*jarak\s*jauh|pensyarah|kod\s*&\s*tajuk)", blob, re.I):
        return "tee_ms"
    if re.search(r"(?:tee[\s_\-]*en|theological\s*education\s*by\s*extension)", blob, re.I):
        return "tee_en"
    if re.search(r"\b(?:M\.?Th|D\.?Min|Ph\.?D|Postgraduate|THM\s*5)\b", blob, re.I):
        return "postgrad"
    if re.search(r"[\u4e00-\u9fff]", blob):
        return "tee_zh"
    return "registry"


def extract_outline_metadata(filename: str, data: bytes) -> dict:
    fname = os.path.basename(filename or "")
    low_fn = fname.lower()
    if low_fn.endswith(".docx") or (data[:2] == b"PK" and b"word/document.xml" in data[:4096]):
        source = "docx_xml_table"
        pairs, lines = _extract_docx_xml_pairs(data)
    else:
        source = "text_fallback"
        pairs, lines = _extract_pdf_or_text_lines(fname, data)

    code = ""
    title = ""
    raw_lecturer = ""
    raw_lect_code = ""
    year = ""
    semester = ""
    explicit_dept = ""
    progs_found = []

    K_CODE_TITLE = re.compile(
        r"^(?:課程代碼與名稱|课程代码与名称|課程編號及名稱|课程编号及名称|課程編號與名稱|课程编号与名称|"
        r"course\s*code\s*(?:&|and|/)\s*(?:title|name)|course\s*name|kod\s*(?:&|dan|/)\s*tajuk\s*kursus)$",
        re.I,
    )
    K_CODE = re.compile(r"^(?:課程代碼|课程代码|課程編號|课程编号|科目代碼|科目代码|course\s*code|kod\s*kursus)$", re.I)
    K_TITLE = re.compile(r"^(?:課程名稱|课程名称|科目名稱|科目名称|course\s*title|subject\s*title|tajuk\s*kursus|nama\s*kursus)$", re.I)
    K_LECT = re.compile(r"^(?:授課講師|授课讲师|授課教師|授课教师|講師|讲师|教師|教师|lecturer|instructor|teacher|pensyarah|pengajar)$", re.I)
    K_LCODE = re.compile(r"^(?:講師代碼|讲师代码|lecturer\s*code|instructor\s*code|initials|kod\s*pensyarah)$", re.I)
    K_TERM = re.compile(r"^(?:學年|学年|學期|学期|academic\s*year|year|semester|term|tahun|semester\s*/\s*tahun)$", re.I)
    K_PROG = re.compile(r"^(?:學程|学程|課程類別|课程类别|programme|program|degree|program\s*pengajian)$", re.I)
    K_DEPT = re.compile(r"^(?:部門|部门|學部|学部|department|dept|jabatan)$", re.I)

    for k_raw, v_raw in pairs:
        k_norm = re.sub(r"[:：\*]+$", "", k_raw).strip()
        v_norm = v_raw.strip()
        if not v_norm:
            continue
        if K_CODE_TITLE.match(k_norm):
            c_part, t_part = _split_code_and_title(v_norm)
            if c_part and not code:
                code = c_part
            if t_part and not title:
                title = t_part
        elif K_CODE.match(k_norm) and not code:
            c_part, t_part = _split_code_and_title(v_norm)
            code = c_part or v_norm.upper()
            if t_part and not title:
                title = t_part
        elif K_TITLE.match(k_norm) and not title:
            c_part, t_part = _split_code_and_title(v_norm)
            if c_part and not code:
                code = c_part
            title = t_part or _clean_course_title(v_norm)
        elif K_LECT.match(k_norm) and not raw_lecturer:
            raw_lecturer = v_norm
        elif K_LCODE.match(k_norm) and not raw_lect_code:
            raw_lect_code = v_norm
        elif K_TERM.match(k_norm):
            ym = re.search(r"\b(20\d{2})\b", v_norm)
            if ym and not year:
                year = ym.group(1)
            if not semester:
                if re.search(r"(?:1st|first|sem(?:ester)?\s*1|第一學期|第一学期|semester\s*pertama)", v_norm, re.I):
                    semester = "1st Semester"
                elif re.search(r"(?:2nd|second|sem(?:ester)?\s*2|第二學期|第二学期|semester\s*kedua)", v_norm, re.I):
                    semester = "2nd Semester"
                elif re.search(r"(?:year\s*end|break|密集|暑期|年終|年终|cuti\s*akhir)", v_norm, re.I):
                    semester = "Year End Break"
        elif K_PROG.match(k_norm):
            for pc in PROG_CODES:
                if re.search(rf"\b{re.escape(pc)}\b", v_norm) and pc not in progs_found:
                    progs_found.append(pc)
        elif K_DEPT.match(k_norm) and not explicit_dept:
            explicit_dept = v_norm

    # Fallback from top document lines & filename if still missing
    top_blob = "\n".join(lines[:30])
    if not code or not title:
        for ln in lines[:15]:
            c_part, t_part = _split_code_and_title(ln)
            if c_part and t_part:
                if not code:
                    code = c_part
                if not title:
                    title = t_part
                break

    if not code or not title:
        stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", fname).strip()
        stem = re.sub(r"(?:[_\-\s]+(?:Course\s*Syllabus|Syllabus|Course\s*Outline|Outline|reading\s*list|[A-Z]{2,4}|v\d+))+$", "", stem, flags=re.I).strip()
        c_fn, t_fn = _split_code_and_title(stem)
        if c_fn and not code:
            code = c_fn
        if t_fn and not title:
            title = t_fn

    if not year:
        ym = re.search(r"\b(202[4-9]|203\d)\b", f"{top_blob}\n{fname}")
        if ym:
            year = ym.group(1)

    if not semester:
        if re.search(r"(?:1st\s*Semester|Semester\s*1|第一學期|第一学期|20\d{2}S1)", f"{top_blob}\n{fname}", re.I):
            semester = "1st Semester"
        elif re.search(r"(?:2nd\s*Semester|Semester\s*2|第二學期|第二学期|20\d{2}S2)", f"{top_blob}\n{fname}", re.I):
            semester = "2nd Semester"

    if not progs_found:
        for pc in PROG_CODES:
            if re.search(rf"\b{re.escape(pc)}\b", top_blob):
                progs_found.append(pc)

    instructor, lect_code = _resolve_lecturer(raw_lecturer, raw_lect_code, fname)
    suggested_dept = _infer_dept(explicit_dept, f"{code} {title} {' '.join(progs_found)} {top_blob[:400]} {fname}")

    parsed = {
        "course_code": code,
        "course_title": title,
        "instructor": instructor,
        "lecturer": instructor,
        "lecturer_initials": lect_code,
        "lecturer_code": lect_code,
        "year": year,
        "semester": semester,
        "programme": ", ".join(progs_found),
        "programmes": progs_found,
        "suggested_dept": suggested_dept,
        "department": suggested_dept,
    }
    res = {"ok": True, "source": source, "parsed": parsed}
    res.update(parsed)
    return res


# === STM_META_POSTFIX_V7 ===
_STM_BAD_INI = {
    "PDF","DOC","DOCX","CSV","TXT","STM","TEE","BM","ZH","EN","MS","ENG","CHI",
    "NEW","OLD","REV","FINAL","DRAFT","SYLL","LIST","SEM","BD","BTH","MDIV",
    "MTH","DMIN","MCS","BCS","DIP"
}
_STM_MS_KW = (
    "kitab", "nabi", "eksegesis", "perjanjian", "alkitab", "teologi", "gereja",
    "sejarah", "pengantar", "pelayanan", "kaunseling", "khutbah", "pensyarah",
    "kursus", "bahasa melayu"
)

def _stm_extract_fn_initials(filename: str) -> str:
    stem = re.sub(r"\.[^.]+$", "", (filename or "").strip())
    stem = re.sub(r"(?:[_\-\s]+(?:v\d+|rev\d*|final|draft|copy|reading[\s_]*list|\(\d+\)))+$", "", stem, flags=re.I)
    for pat in (r"\(([A-Z]{2,4})\)\s*$", r"(?:[_\-\s])([A-Z]{2,4})\s*$"):
        m = re.search(pat, stem)
        if m and m.group(1) not in _STM_BAD_INI:
            return m.group(1)
    return ""

_stm_orig_extract_v7 = extract_outline_metadata

def extract_outline_metadata(filename: str, raw_bytes: bytes):
    res = _stm_orig_extract_v7(filename, raw_bytes)
    if not isinstance(res, dict):
        return res
    parsed = res.get("parsed") if isinstance(res.get("parsed"), dict) else {}
    ini = (res.get("lecturer_initials") or parsed.get("lecturer_initials") or res.get("instructor_code") or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2,5}", ini) or ini in _STM_BAD_INI:
        ini = ""
    if not ini:
        ini = _stm_extract_fn_initials(filename)
    res["lecturer_initials"] = ini
    res["instructor_code"] = ini
    parsed["lecturer_initials"] = ini
    parsed["instructor_code"] = ini

    blob = f"{filename} {res.get('course_title', '')} {parsed.get('course_title', '')}".lower()
    dept = (res.get("suggested_dept") or res.get("department") or parsed.get("suggested_dept") or "").strip()
    if (not dept or dept == "registry") and not re.search(r"[\u4e00-\u9fff]", blob):
        if any(k in blob for k in _STM_MS_KW):
            dept = "tee_ms"
            res["department"] = dept
            res["suggested_dept"] = dept
            parsed["department"] = dept
            parsed["suggested_dept"] = dept

    res["parsed"] = parsed
    return res

# === STM_OUTLINE_META_V3_PATCH ===
import base64 as _v3_b64
import json as _v3_json
import os as _v3_os
import re as _v3_re
import urllib.request as _v3_ureq
from pathlib import Path as _v3_Path

_V3_CJK_RE = _v3_re.compile("[\u4e00-\u9fff]")
_V3_INIT_STOP = {
    "PDF", "DOC", "DOCX", "CSV", "TXT", "XLS", "XLSX", "ZIP",
    "SEM", "TEE", "STM", "NEW", "OLD", "EDIT", "FINAL", "DRAFT",
    "BM", "EN", "CN", "ZH", "MS", "TA", "REV", "VER", "LIST", "V1", "V2"
}

def _v3_parse_filename(fname: str) -> tuple[str, str, str, str]:
    stem = _v3_Path(fname or "").stem.strip()
    if not stem:
        return "", "", "", ""
    # Strip trailing copy numbers "(1)", version markers "_v9", "_final", "_reading list"
    prev = None
    while prev != stem:
        prev = stem
        stem = _v3_re.sub(
            r"(?:\s*\(\d+\)|[_\-\s]+(?:v\d+|ver\d+|rev\d*|final|draft|copy|reading[\s_\-]*list|course[\s_\-]*syllabus|syllabus|outline))+$",
            "",
            stem,
            flags=_v3_re.I,
        ).strip()

    year = ""
    initials = ""
    # Iteratively peel trailing year (e.g. _2027, _2027S1) and trailing pure-letter lecturer code (e.g. _CKC, (CKC))
    for _ in range(3):
        m_yr = _v3_re.search(r"[_\-\s\(]+(202[0-9]|203[0-5])(?:[_\-\s]?S[12])?\)?$", stem, flags=_v3_re.I)
        if m_yr:
            if not year:
                year = m_yr.group(1)
            stem = stem[:m_yr.start()].strip(" _-")
            continue
        m_ini = _v3_re.search(r"(?:[_\-\s]+|\(\s*)([A-Z]{2,5})\s*\)?$", stem)
        if m_ini and m_ini.group(1).upper() not in _V3_INIT_STOP:
            if not initials:
                initials = m_ini.group(1).upper()
            stem = stem[:m_ini.start()].strip(" _-")
            continue
        break

    # Strip leading sequence number + year like "12 2027 灵恩运动初探" or "2027 灵恩运动初探"
    m_lead_yr = _v3_re.match(r"^(?:\d{1,3}[\s._\-]+)?(202[0-9]|203[0-5])[\s._\-]+(.+)$", stem)
    if m_lead_yr:
        if not year:
            year = m_lead_yr.group(1)
        stem = m_lead_yr.group(2).strip()
    else:
        # Strip bare leading index like "12 灵恩运动初探" (when not followed by digits)
        stem = _v3_re.sub(r"^\d{1,2}[\s._\-]+(?=[A-Za-z\u4e00-\u9fff])", "", stem).strip()

    stem_clean = _v3_re.sub(r"[_\s]+", " ", stem).strip(" -_")
    code = ""
    title = stem_clean
    m_code = _v3_re.match(r"^([A-Za-z]{2,5}\s*-?\s*\d{3,5}[A-Za-z]?)(?![A-Za-z0-9])[\s._\-:：]*(.*)$", stem_clean)
    if m_code:
        code = _v3_re.sub(r"\s+", "", m_code.group(1)).upper()
        title = m_code.group(2).strip(" -_:：")
    title = _v3_re.sub(r"\s*(?:Course\s+Syllabus|Course\s+Outline|Syllabus)\s*$", "", title, flags=_v3_re.I).strip()
    return code, title, initials, year

def _v3_clean_lecturer_code(val: str, fname: str, instructor: str = "") -> str:
    s = (val or "").strip().upper()
    if _v3_re.fullmatch(r"[A-Z]{2,5}", s) and s not in _V3_INIT_STOP:
        return s
    _, _, f_init, _ = _v3_parse_filename(fname)
    if f_init:
        return f_init
    if instructor and not _V3_CJK_RE.search(instructor):
        parts = [
            w for w in _v3_re.findall(r"[A-Za-z]+", instructor)
            if w.lower() not in {"rev", "dr", "prof", "ps", "pr", "pd", "pdt", "mr", "ms", "mrs", "mdm", "pastor", "pendeta"}
        ]
        if 2 <= len(parts) <= 4:
            return "".join(w[0].upper() for w in parts)
    return ""

def _v3_gemini_pdf_vision(fname: str, raw: bytes) -> dict:
    if not (fname or "").lower().endswith(".pdf") or not raw or len(raw) > 15 * 1024 * 1024:
        return {}
    key = ""
    try:
        if "_load_env_key" in globals():
            key = _load_env_key() or ""
    except Exception:
        pass
    if not key:
        key = _v3_os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return {}

    prompt = (
        "You are visually inspecting a Theological Seminary (STM) course outline PDF (may be Chinese, English, or Malay, "
        "possibly scanned or using custom embedded fonts). Read the visual page layout carefully (header, title banner, top tables, first 2 pages).\n"
        "Return ONLY valid JSON with these exact keys:\n"
        "- course_code: exact alphanumeric course code printed in the document (e.g. PRC2200C, CTH2301C, BOT 1500, BNT1010, THE51010). Return empty string \"\" ONLY if no course code exists anywhere in the PDF.\n"
        "- course_title: exact course title in the document's primary language (e.g. 灵恩运动初探 or 初级辅导学（Basic Counselling）). Never return the seminary name or address.\n"
        "- instructor: lecturer full name without honorifics (strip 牧师/牧師/博士/传道/傳道/老师/老師/教授/Rev/Dr/Prof/Ps/Pr/Pd/Pdt).\n"
        "- year: 4-digit academic year (e.g. 2027) or \"\".\n"
        "- semester: one of '1st Semester', '2nd Semester', 'Year End Break', or \"\".\n"
        "- programmes: array of STM programme codes found (e.g. ['CertCM','DipCM','BTh','BD','MDiv','MTh','DMin']).\n"
        "- department: one of 'registry', 'postgrad', 'tee_zh', 'tee_en', 'tee_ms', 'tee_ta', or \"\"."
    )
    payload = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": "application/pdf", "data": _v3_b64.b64encode(raw).decode("ascii")}},
                {"text": prompt},
            ]
        }],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
    }
    raw_body = _v3_json.dumps(payload).encode("utf-8")

    env_model = _v3_os.environ.get("GEMINI_MODEL", "").strip()
    models = []
    for m in (env_model, "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash"):
        if m and m not in models:
            models.append(m)

    for m in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={key}"
        try:
            req = _v3_ureq.Request(url, data=raw_body, headers={"Content-Type": "application/json"})
            with _v3_ureq.urlopen(req, timeout=28) as resp:
                body = _v3_json.loads(resp.read().decode("utf-8"))
            txt = body["candidates"][0]["content"]["parts"][0]["text"].strip()
            txt = _v3_re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=_v3_re.I).strip()
            data = _v3_json.loads(txt)
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return {}

_orig_extract_outline_metadata_v3 = extract_outline_metadata

def extract_outline_metadata(filename: str, raw: bytes) -> dict:
    res = _orig_extract_outline_metadata_v3(filename, raw)
    if not isinstance(res, dict):
        return res
    p = res.get("parsed") if isinstance(res.get("parsed"), dict) else dict(res)

    f_code, f_title, f_init, f_year = _v3_parse_filename(filename or "")

    # 1) If PDF is missing course_code OR course_title OR instructor, force native Gemini PDF vision
    is_pdf = (filename or "").lower().endswith(".pdf")
    if is_pdf and raw and (
        not str(p.get("course_code") or "").strip()
        or not str(p.get("course_title") or "").strip()
        or not str(p.get("instructor") or p.get("lecturer") or "").strip()
    ):
        ai = _v3_gemini_pdf_vision(filename or "", raw)
        if ai:
            ai_code = _v3_re.sub(r"\s+", "", str(ai.get("course_code") or "").strip()).upper()
            if ai_code and _v3_re.match(r"^[A-Z]{2,5}-?\d{3,5}[A-Z]?$", ai_code):
                if not str(p.get("course_code") or "").strip():
                    p["course_code"] = ai_code
            ai_title = str(ai.get("course_title") or "").strip()
            if ai_title and not str(p.get("course_title") or "").strip():
                p["course_title"] = ai_title
            ai_inst = str(ai.get("instructor") or "").strip()
            if ai_inst and not str(p.get("instructor") or p.get("lecturer") or "").strip():
                ai_inst = _v3_re.sub(r"^(?:牧师|牧師|博士|传道|傳道|老师|老師|教授)\s*|\s*(?:牧师|牧師|博士|传道|傳道|老师|老師|教授)$", "", ai_inst)
                ai_inst = _v3_re.sub(r"\b(?:Rev|Dr|Prof|Ps|Pr|Pd|Pdt|Pendeta|Pastor)\b\.?\s*", "", ai_inst, flags=_v3_re.I).strip()
                p["instructor"] = ai_inst
                p["lecturer"] = ai_inst
            ai_yr = str(ai.get("year") or "").strip()
            if _v3_re.fullmatch(r"20[2-3]\d", ai_yr) and not str(p.get("year") or "").strip():
                p["year"] = ai_yr
                p["academic_year"] = ai_yr
            ai_sem = str(ai.get("semester") or "").strip()
            if ai_sem and not str(p.get("semester") or "").strip():
                p["semester"] = ai_sem
            ai_progs = ai.get("programmes")
            if isinstance(ai_progs, list) and ai_progs and not p.get("programmes"):
                p["programmes"] = [str(x).strip() for x in ai_progs if str(x).strip()]
            ai_dept = str(ai.get("department") or "").strip()
            if ai_dept in ("registry", "postgrad", "tee_zh", "tee_en", "tee_ms", "tee_ta") and not str(p.get("department") or "").strip():
                p["department"] = ai_dept
                p["suggested_dept"] = ai_dept
            if ai_code or ai_title:
                res["source"] = "gemini_pdf_vision"

    # 2) Clean filename fallback when PDF genuinely lacks title/code/year
    if not str(p.get("course_code") or "").strip() and f_code:
        p["course_code"] = f_code
    if not str(p.get("course_title") or "").strip() and f_title:
        p["course_title"] = f_title
    if not str(p.get("year") or "").strip() and f_year:
        p["year"] = f_year
        p["academic_year"] = f_year

    # 3) Strictly sanitize lecturer_code / lecturer_initials (NEVER allow 2027 or CJK)
    inst_now = str(p.get("instructor") or p.get("lecturer") or "").strip()
    clean_lc = _v3_clean_lecturer_code(
        str(p.get("lecturer_initials") or p.get("lecturer_code") or ""),
        filename or "",
        inst_now,
    )
    p["lecturer_initials"] = clean_lc
    p["lecturer_code"] = clean_lc

    # 4) Sync parsed dict & top-level response keys
    if isinstance(res.get("parsed"), dict):
        res["parsed"].update(p)
    for k in (
        "course_code", "course_title", "instructor", "lecturer",
        "lecturer_initials", "lecturer_code", "year", "academic_year",
        "semester", "programme", "programmes", "department", "suggested_dept"
    ):
        if k in p:
            res[k] = p[k]
    return res
