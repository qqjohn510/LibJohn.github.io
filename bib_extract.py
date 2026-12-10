from site_config import get_site_config as _get_site_cfg
import concurrent.futures
import html
import http.cookiejar
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)
logging.getLogger("pypdf._reader").setLevel(logging.ERROR)

try:
    from opencc import OpenCC as _OpenCC
    _S2T = _OpenCC("s2t")
    _T2S = _OpenCC("t2s")
except Exception:
    _S2T = _T2S = None

GEMINI_MODELS = [
    ("gemini-3.5-flash-lite", 60),
    ("gemini-3.8-flash", 75),
    ("gemini-4-hydrogen", 75),
]

CF_MODELS = [
    (
        "@cf/google/gemma-4-26b-a4b-it",
        60,
        {
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_object"},
            "max_completion_tokens": 4096,
        },
    ),
    (
        "@cf/qwen/qwen3.8-27b",
        60,
        {
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_object"},
            "max_completion_tokens": 4096,
        },
    ),
    (
        "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        50,
        {"max_tokens": 3600},
    ),
]
CF_MODEL_PRIMARY = CF_MODELS[0][0]
CF_MODEL_BACKUP = CF_MODELS[1][0]

KOHA_BASE = (_get_site_cfg().get("opac_url") or "")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
CACHE_FILE = Path("/app/data/bib_cache_v11.json")

_CJ = http.cookiejar.CookieJar()
_OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(_CJ))
_CK_LOCK = threading.Lock()
_CACHE_LOCK = threading.Lock()
_COOLDOWN_LOCK = threading.Lock()
_CF_COOLDOWN: dict[str, float] = {}
_GEMINI_MODEL_COOLDOWN: dict[str, float] = {}

_BAD_PUB_RE = re.compile(
    r"^(?:中译|中譯|英文版|增修版|修订版|修訂版|再版|初版|上下册|上下冊|上下卷|上册|下册|全一册|译|譯|"
    r"香港|台北|台北市|新北市|新北|台中|台南|高雄|新加坡|芙蓉|雪兰莪|吉隆坡|美国|美國|英国|英國|中国|中國|台湾|台灣|"
    r"south\s+pasadena|grand\s+rapids|downers\s+grove|london|new\s+york|nashville|minneapolis|peabody|wheaton|"
    r"eugene|eugene,?\s*or|california|belmont,?\s*ca|delhi|ventura|milton\s+keynes|louisville,?\s*ky\.?|"
    r"collegeville|dallas|sheffield|leicester|edinburgh|new\s+jersey|boston|singapore|kl|kuala\s+lumpur|bandung|jakarta)$",
    re.I,
)

_EN_STOPWORDS = {
    "the", "a", "an", "of", "and", "in", "to", "for", "on", "with", "at", "by", "from",
    "into", "as", "is", "are", "its", "their", "our", "your", "new", "edition", "ed", "vol", "vols",
}

_URL_RE = re.compile(
    r"(?:https?://|www\.|\b[a-z0-9\-]+\.(?:com|org|net|edu|gov|my|uk|io|info|bible)\b)",
    re.I,
)
_SCHEDULE_DATE_RE = re.compile(
    r"(?:^\d{1,2}[/\-.]\d{1,2}(?:[/\-.]\d{2,4})?(?:\s|$)|"
    r"公共假期|阅读周|閱讀週|农历新年|農曆新年|补课|補課|禁食祷告|教牧学校|"
    r"课程简介|課程簡介|课程目的|課程目的|课程大纲|課程大綱|时间表|時間表|课堂指定的阅读|指定阅读/参考|"
    r"电影心得|電影心得|电影链接|呈交日期|呈交方式|文件命名|评分分项|評分分項|学习宗旨|學習宗旨|作业要求|作業要求|"
    r"course\s*(?:outline|schedule|objective|description|overview|policy)|"
    r"method\s+of\s+assessment|grading\s+rubric|learning\s+outcomes?|lecture\s*notes?|handouts?|powerpoint|\bpptx?\b|"
    r"youtube|vimeo|spotify|podcast|documentary|nota\s*kuliah|peperiksaan|tayangan)",
    re.I,
)
_MALAY_SYLLABUS_RE = re.compile(
    r"^(?:memperkenalkan|menjelaskan|menganalisis|merancang|mengetahui|mengenal\s+pasti|"
    r"menghuraikan|menilai|mengaplikasikan|menyatakan|membincangkan|memahami|"
    r"jadual\s+kursus|refleksi\s+dan\s+perbincangan|tajuk\s+program|latar\s+belakang|"
    r"objektif\s+program|kesimpulan|hasil\s+pembelajaran|penilaian|tugasan|apakah\s+pandangan|"
    r"•\s*apakah|pendahuluan|pengenalan|contoh\s*:?)\b",
    re.I,
)
_JOURNAL_OR_ARTICLE_RE = re.compile(
    r"(?:期刊|学刊|學刊|季刊|学报|學報|第\s*\d+\s*期|\bjournal\s+of\b|\bvol\.?\s*\d+\s*[,:;]\s*no\.?\s*\d+|\bissn\b|\bdoi\s*:|online\s+article|blog\s+post)",
    re.I,
)
_EDITION_OR_SERIES_ONLY_RE = re.compile(
    r"^(?:\d+(?:st|nd|rd|th)\s+ed\.?|first|second|third|fourth|fifth\s+edition|rev\.?\s*ed\.?|revised\s+edition|"
    r"bntc|tntc|nicnt|nicot|wbc|icc|ab|et|becnt|pnct|tpintc|ivp|wjk|scm|word\s+biblical\s+commentary)$",
    re.I,
)


def _load_cache() -> dict:
    try:
        if CACHE_FILE.exists():
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _save_cache(data: dict) -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def clear_file_cache(stored_name: str) -> None:
    sn = Path(str(stored_name or "")).name
    if not sn:
        return
    with _CACHE_LOCK:
        cache = _load_cache()
        keys = [k for k in cache if k.startswith(sn + ":")]
        if keys:
            for k in keys:
                del cache[k]
            _save_cache(cache)


def _clean_publisher_val(pub: str) -> str:
    s = re.sub(r"\s+", " ", str(pub or "")).strip(" ：:·,，.。;；/\"'“”()（）")
    if not s:
        return ""
    if "：" in s or ":" in s:
        left, right = re.split(r"[：:]", s, maxsplit=1)
        if _BAD_PUB_RE.fullmatch(left.strip()) and right.strip():
            s = right.strip(" ：:·,，.。;；/\"'“”()（）")
    if not s or _BAD_PUB_RE.fullmatch(s) or re.fullmatch(r"(?:19|20)\d{2}", s):
        return ""
    return s[:70]


def _looks_like_non_book(title: str, author: str = "", publisher: str = "", note: str = "") -> bool:
    t = re.sub(r"\s+", " ", str(title or "")).strip()
    au = re.sub(r"\s+", " ", str(author or "")).strip()
    nt = re.sub(r"\s+", " ", str(note or "")).strip()

    if not t or len(t) < 2:
        return True
    if ("》" in t and "《" not in t) or ("《" in t and "》" not in t):
        return True
    if _URL_RE.search(t):
        return True
    if _SCHEDULE_DATE_RE.search(t):
        return True
    if _MALAY_SYLLABUS_RE.search(t):
        return True
    if _EDITION_OR_SERIES_ONLY_RE.fullmatch(t):
        return True
    if _JOURNAL_OR_ARTICLE_RE.search(t) or _JOURNAL_OR_ARTICLE_RE.search(nt):
        return True
    if re.fullmatch(r"(?:the\s+shack|陋室|the\s+shack\s*[（(]?(?:中译|中譯)?[:：]?\s*陋室[）)]?)", t, re.I):
        return True
    if re.match(
        r"^(?:中译|中譯|版[)）]|香港\s*[：:]|台北市?\s*[：:]|新北市?\s*[：:]|新加坡\s*[：:]|"
        r"Grand\s+Rapids\s*:|London\s*:|New\s+York\s*:|Westminster\s+John\s+Knox\s+Press\b)",
        t,
        re.I,
    ):
        return True
    if re.search(r"[。.；;]\s*(?:香港|台北市?|新北市?|新加坡|South\s+Pasadena)\s*[：:]", t, re.I):
        return True
    if not au and re.search(r"\b(?:Press|Publishers?|Publishing|Books?),?\s*(?:19|20)\d{2}\.?$", t, re.I) and len(t) < 75:
        return True
    if re.fullmatch(r"[\d\s.\-_/:：]+", t):
        return True
    if not au and not publisher and len(t) >= 24 and re.search(r"[。.？?]$", t):
        return True
    if re.fullmatch(r"[A-Z][a-z]+", t) and re.search(r"(?:,\s*[A-Z]\.?$|,\s*$)", au):
        return True
    return False


def _zh_variants_orig(txt: str) -> list[str]:
    base = re.sub(r"\s+", " ", str(txt or "")).strip()
    if not base:
        return []
    out = []
    for fn in (_S2T, None, _T2S):
        try:
            v = re.sub(r"\s+", " ", fn.convert(base) if fn else base).strip()
            if v and v not in out:
                out.append(v)
        except Exception:
            pass
    for _v in list(out):
        if '2000' in _v and _v.replace('2000', '二千') not in out:
            out.append(_v.replace('2000', '二千'))
    return out or [base]



def _zh_variants(txt: str) -> list[str]:
    base = _zh_variants_orig(txt)
    out: list[str] = []
    for v in base:
        if v and v not in out:
            out.append(v)
        if "2000" in v:
            for rep in ("二千年", "二千"):
                alt = v.replace("2000", rep)
                if alt not in out:
                    out.append(alt)
        elif "二千年" in v:
            for rep in ("2000", "二千"):
                alt = v.replace("二千年", rep)
                if alt not in out:
                    out.append(alt)
    return out

def _spelling_variants(txt: str) -> list[str]:
    out = [txt]
    pairs = [
        (r"\bcounselling\b", "counseling"),
        (r"\bcounseling\b", "counselling"),
        (r"\bcounsellor\b", "counselor"),
        (r"\bcounselor\b", "counsellor"),
        (r"\bbehaviour\b", "behavior"),
        (r"\bbehavior\b", "behaviour"),
        (r"\bcentre\b", "center"),
        (r"\bcenter\b", "centre"),
        (r"\bprogramme\b", "program"),
    ]
    for pat, rep in pairs:
        if re.search(pat, txt, re.I):
            v = re.sub(pat, rep, txt, flags=re.I)
            if v not in out:
                out.append(v)
    for cur in list(out):
        if "2000" in cur:
            v = cur.replace("2000", "二千")
            if v not in out:
                out.append(v)
        elif "二千" in cur:
            v = cur.replace("二千", "2000")
            if v not in out:
                out.append(v)
    return out



_CN_NUM_MAP = {
    "一": 1, "二": 2, "两": 2, "兩": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    "十一": 11, "十二": 12, "十三": 13, "十四": 14, "十五": 15,
    "十六": 16, "十七": 17, "十八": 18, "十九": 19, "二十": 20,
}

_ROMAN_NUM_MAP = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5,
    "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10,
    "xi": 11, "xii": 12, "xiii": 13, "xiv": 14, "xv": 15,
    "xvi": 16, "xvii": 17, "xviii": 18, "xix": 19, "xx": 20,
}

def _parse_vol_num(raw: str) -> int:
    s = str(raw or "").strip().lower()
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    if s in _CN_NUM_MAP:
        return _CN_NUM_MAP[s]
    if s in _ROMAN_NUM_MAP:
        return _ROMAN_NUM_MAP[s]
    return 0

def _extract_volume_tokens(text: str) -> set[str]:
    """Extract normalized volume/part tokens such as {'vol:4'} or {'part:upper'}."""
    s = str(text or "")
    tokens = set()
    # Chinese patterns: 卷4, 卷四, 第4卷, 第四册, 册二, 部三, 辑1
    for m in re.finditer(r"(?:第\s*)?((?<![0-9])[0-9]{1,2}|二十|[一二两兩三四五六七八九十]{1,3})\s*[卷冊册部輯辑]", s):
        n = _parse_vol_num(m.group(1))
        if 1 <= n <= 50:
            tokens.add(f"vol:{n}")
    for m in re.finditer(r"[卷冊册部輯辑]\s*([0-9]{1,2}|二十|[一二两兩三四五六七八九十]{1,3})", s):
        n = _parse_vol_num(m.group(1))
        if 1 <= n <= 50:
            tokens.add(f"vol:{n}")
    # Upper / Middle / Lower part markers: 上册, 中卷, 下册, (上), （下）
    for m in re.finditer(r"(?:([上中下])\s*[卷冊册部]|[（(]\s*([上中下])\s*[）)])", s):
        ch = m.group(1) or m.group(2)
        if ch == "上":
            tokens.add("part:upper")
        elif ch == "中":
            tokens.add("part:middle")
        elif ch == "下":
            tokens.add("part:lower")
    # English / Roman patterns: Vol. 4, Volume IV, V.4, Pt. 2, Book 3
    for m in re.finditer(r"\b(?:vol(?:ume)?|v|pt|part|book|bk|tome)\.?\s*([0-9]{1,2}|xx|xix|xviii|xvii|xvi|xv|xiv|xiii|xii|xi|x|ix|viii|vii|vi|v|iv|iii|ii|i)\b", s, re.I):
        n = _parse_vol_num(m.group(1))
        if 1 <= n <= 50:
            tokens.add(f"vol:{n}")
    return tokens

def _normalize_title_numerals(text: str) -> str:
    """Align common Chinese/Arabic year & century numerals (e.g. 2000 <-> 二千, 21世纪 <-> 二十一世纪)."""
    s = str(text or "")
    s = s.replace("二千年", "2000年").replace("二千", "2000")
    s = s.replace("二十一世紀", "21世纪").replace("二十一世纪", "21世纪")
    s = s.replace("二十世紀", "20世纪").replace("二十世纪", "20世纪")
    # Strip explicit volume markers before base title comparison so volume weight is handled cleanly
    s = re.sub(r"[（(]\s*(?:第\s*)?(?:(?<![0-9])[0-9]{1,2}|二十|[一二两兩三四五六七八九十上中下]{1,3})\s*[卷冊册部輯辑]?\s*[）)]", " ", s)
    s = re.sub(r"(?:第\s*)?(?:[0-9]{1,2}|二十|[一二两兩三四五六七八九十]{1,3})\s*[卷冊册部輯辑]", " ", s)
    s = re.sub(r"\b(?:vol(?:ume)?|pt|part|book|bk)\.?\s*(?:[0-9]{1,2}|xx|xix|xviii|xvii|xvi|xv|xiv|xiii|xii|xi|x|ix|viii|vii|vi|v|iv|iii|ii|i)\b", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()

def _norm_compare_orig(s: str) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    if _T2S is not None:
        try:
            s = _T2S.convert(s)
        except Exception:
            pass
    s = re.sub(r"\bcounselling\b", "counseling", s, flags=re.I)
    s = re.sub(r"\bcounsellor\b", "counselor", s, flags=re.I)
    s = re.sub(r"\bbehaviour\b", "behavior", s, flags=re.I)
    return s.lower()



def _norm_compare(s: str) -> str:
    out = _norm_compare_orig(s)
    return out.replace("2000年", "二千").replace("2000", "二千").replace("二千年", "二千")

def _title_similarity(query_title: str, koha_title: str) -> float:
    q_vols = _extract_volume_tokens(query_title)
    k_vols = _extract_volume_tokens(koha_title)

    qn_raw = _norm_compare(query_title)
    kn_raw = _norm_compare(koha_title)
    qn = _norm_compare(_normalize_title_numerals(query_title)) or qn_raw
    kn = _norm_compare(_normalize_title_numerals(koha_title)) or kn_raw
    if not qn or not kn:
        return 0.0

    # Base similarity on volume-stripped & numeral-aligned core titles
    if qn == kn:
        base_sim = 1.0
    elif len(qn) >= 4 and (qn in kn or kn in qn):
        shorter = min(len(qn), len(kn))
        longer = max(len(qn), len(kn))
        base_sim = 0.86 + 0.14 * (shorter / max(1, longer))
    else:
        q_chars = set(qn)
        k_chars = set(kn)
        overlap = len(q_chars & k_chars) / max(1, len(q_chars))
        q_words = [w for w in re.findall(r"[a-z0-9]{2,}|[\u4e00-\u9fff]", qn)]
        k_words = set(re.findall(r"[a-z0-9]{2,}|[\u4e00-\u9fff]", kn))
        w_ov = (sum(1 for w in q_words if w in k_words) / max(1, len(q_words))) if q_words else overlap
        base_sim = max(overlap * 0.9, w_ov)

    # Apply volume alignment bonus/penalty when query specifies a volume
    if q_vols and k_vols:
        if q_vols & k_vols:
            return min(1.35, base_sim + 0.35)
        else:
            return max(0.0, base_sim - 0.30)
    return min(1.0, base_sim)

def _author_tokens(author: str) -> list[str]:
    a = str(author or "")
    raw_parts = re.split(r"[（()）,，、;&＆/]+|\band\b|\bdan\b", a, flags=re.I)
    toks = []
    for part in raw_parts:
        part = re.sub(r"\b(ed|eds|editor|editors|trans|translator|by|著|编|編|译|譯|主编|主編|合著)\b", " ", part, flags=re.I)
        for w in re.findall(r"[\u4e00-\u9fff]{2,}|[A-Za-zÀ-ÖØ-öø-ÿ'\-]{3,}", part):
            wl = w.lower()
            if wl not in toks:
                toks.append(wl)
    return toks


_KOHA_TLS = threading.local()
_KOHA_HDRS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": f"{KOHA_BASE}/",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Dest": "document",
    "Upgrade-Insecure-Requests": "1",
}


def _get_koha_session(timeout: int = 10, reset: bool = False):
    cj = getattr(_KOHA_TLS, "cj", None)
    op = getattr(_KOHA_TLS, "op", None)
    if cj is None or op is None or reset:
        cj = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        _KOHA_TLS.cj = cj
        _KOHA_TLS.op = op
    if len(cj) == 0:
        try:
            op.open(urllib.request.Request(f"{KOHA_BASE}/", headers=_KOHA_HDRS), timeout=timeout).read(65536)
        except Exception:
            pass
    return op


def _koha_get(url: str, timeout: int = 10) -> tuple[str, str]:
    for attempt in range(3):
        op = _get_koha_session(timeout=timeout, reset=(attempt > 0))
        try:
            time.sleep(0.08)
            with op.open(urllib.request.Request(url, headers=_KOHA_HDRS), timeout=timeout) as r:
                return r.geturl(), r.read(280000).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code in (403, 429, 502, 503) and attempt < 2:
                time.sleep(1.0 * (attempt + 1))
                continue
            raise
    return url, ""


def _richness_score(it: dict) -> tuple:
    cat_rank = {"Required": 3, "Assigned / Red-Spot": 2, "Recommended": 1}.get(it.get("_category") or "", 0)
    return (
        1 if str(it.get("year") or "").strip() else 0,
        1 if str(it.get("publisher") or "").strip() else 0,
        1 if str(it.get("isbn") or "").strip() else 0,
        len(str(it.get("author") or "").strip()),
        len(str(it.get("title") or "").strip()),
        cat_rank,
    )


def dedup_bib_items(items: list[dict]) -> list[dict]:
    cat_priority = {"Required": 3, "Assigned / Red-Spot": 2, "Recommended": 1}
    kept: list[dict] = []

    def _title_keys(t: str) -> tuple[str, str]:
        t_clean = re.sub(r"[（(][^）)]*[）)]", "", str(t or ""))
        full_k = re.sub(r"[\W_]+", "", _norm_compare(t_clean))[:55]
        main_k = re.sub(r"[\W_]+", "", _norm_compare(re.split(r"[:：—–－]", t_clean)[0]))[:42]
        return full_k, main_k

    def _authors_compatible(a1: str, a2: str) -> bool:
        t1 = set(_author_tokens(a1))
        t2 = set(_author_tokens(a2))
        if not t1 or not t2:
            return True
        if t1 & t2:
            return True
        for x in t1:
            for y in t2:
                if len(x) >= 2 and len(y) >= 2 and (x in y or y in x):
                    return True
        return False

    for raw_it in (items or []):
        if not isinstance(raw_it, dict):
            continue
        it = dict(raw_it)
        fk, mk = _title_keys(it.get("title") or "")
        if not fk:
            continue
        yr = str(it.get("year") or "").strip()
        pub = str(it.get("publisher") or "").strip()
        au = str(it.get("author") or "").strip()

        merged_idx = None
        for idx, ex in enumerate(kept):
            efk, emk = _title_keys(ex.get("title") or "")
            eyr = str(ex.get("year") or "").strip()
            epub = str(ex.get("publisher") or "").strip()
            eau = str(ex.get("author") or "").strip()

            same_full = (fk == efk)
            same_main = (len(mk) >= 12 and mk == emk)
            if not (same_full or same_main):
                continue
            if yr and eyr and yr != eyr:
                continue

            one_bare = (not yr and not pub) or (not eyr and not epub)
            if _authors_compatible(au, eau):
                merged_idx = idx
                break
            if one_bare and ((same_full and len(fk) >= 16) or (same_main and len(mk) >= 16)):
                merged_idx = idx
                break

        if merged_idx is None:
            kept.append(it)
        else:
            ex = kept[merged_idx]
            if _richness_score(it) > _richness_score(ex):
                best, other = dict(it), ex
            else:
                best, other = dict(ex), it
            c1, c2 = ex.get("_category") or "", it.get("_category") or ""
            if cat_priority.get(c2, 0) > cat_priority.get(c1, 0):
                best["_category"] = c2
            elif c1:
                best["_category"] = c1
            for fld in ("author", "publisher", "year", "isbn", "note"):
                if not str(best.get(fld) or "").strip() and str(other.get(fld) or "").strip():
                    best[fld] = other[fld]
            kept[merged_idx] = best

    return kept


def _extract_koha_record_title(detail_html: str) -> str:
    for pat in (
        r'<h1[^>]*class="(?:[^"]*\s)?title(?:\s[^"]*)?"[^>]*>(.*?)</h1>',
        r'<h2[^>]*class="(?:[^"]*\s)?title(?:\s[^"]*)?"[^>]*>(.*?)</h2>',
        r"<title>(.*?)</title>",
    ):
        for m in re.finditer(pat, detail_html, re.S | re.I):
            txt = html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
            txt = re.sub(r"\s+", " ", txt).strip()
            txt = re.sub(r"\s*›.*$", "", txt)
            txt = re.sub(r"^Details\s+for:\s*", "", txt, flags=re.I)
            txt = txt.rstrip(" /:;,-").strip()
            if txt and txt.lower() not in ("log in to your account", "seminary library opac catalog"):
                return txt
    return ""


def _extract_call_numbers(detail_html: str) -> str:
    clean_html = re.sub(r"<!--.*?-->", "", detail_html or "", flags=re.S)
    found = []
    for m in re.findall(r'class="[^"]*call_no[^"]*"[^>]*>(.*?)</t[dh]>', clean_html, re.S | re.I):
        txt = html.unescape(re.sub(r"<[^>]+>", " ", m))
        txt = re.sub(r"\s+", " ", txt).strip()
        if txt and txt.lower() not in ("call number", "call no", "call no.") and txt not in found:
            found.append(txt)
    return " / ".join(found[:3])


def _extract_item_status(detail_html: str) -> str:
    if not detail_html:
        return ""
    clean_html = re.sub(r"<!--.*?-->", "", detail_html, flags=re.S)
    tds = re.findall(r'<td[^>]*class="[^"]*status[^"]*"[^>]*>(.*?)</td>', clean_html, re.S | re.I)
    counts = Counter()
    for td in tds:
        m = re.search(r'<span[^>]*class="[^"]*item-status[^"]*"[^>]*>(.*?)</span>', td, re.S | re.I)
        txt = m.group(1) if m else td
        txt = html.unescape(re.sub(r"<[^>]+>", " ", txt))
        txt = re.sub(r"\s+", " ", txt).strip()
        if txt:
            counts[txt] += 1
    return ", ".join(f"{k} ({v})" for k, v in counts.items())


def _clean_title_for_opac_orig(title: str) -> str:
    t = re.sub(r"\s+", " ", str(title or "")).strip()
    t = re.sub(r"[（(][^）)]*[）)]", " ", t)
    t = re.split(r"[:：—–－/|=]", t)[0].strip()
    t = re.sub(r"(?:第\s*)?(?:(?<![0-9])[0-9]{1,2}|二十|[一二两兩三四五六七八九十上中下]{1,3})\s*[卷冊册部輯辑]\s*$", " ", t)
    t = re.sub(r"\b(?:vol(?:ume)?|pt|part|book|bk)\.?\s*(?:[0-9]{1,2}|xx|xix|xviii|xvii|xvi|xv|xiv|xiii|xii|xi|x|ix|viii|vii|vi|v|iv|iii|ii|i)\s*$", " ", t, flags=re.I)
    t = re.sub(r"[^\w\u4e00-\u9fff'\s-]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()[:65]


_KW_STOPWORDS = {
    "the", "and", "for", "with", "from", "into", "that", "this", "are", "was",
    "were", "been", "being", "have", "has", "had", "does", "did", "will", "would",
    "shall", "should", "may", "might", "must", "can", "could", "about", "after",
    "before", "between", "both", "but", "during", "each", "few", "more", "most",
    "other", "our", "out", "over", "own", "same", "some", "such", "than", "then",
    "there", "these", "they", "those", "through", "under", "until", "very",
    "what", "when", "where", "which", "while", "who", "whom", "why", "you", "your",
    "introduction", "vol", "volume", "edition", "ed", "book", "part",
    "导论", "概论", "引论", "初探", "研究", "修订版", "上册", "中册", "下册",
}

def _extract_kw_terms(title: str, max_terms: int = 6) -> list[str]:
    """Extract core English words (>=3 chars) and Chinese title phrases for Koha idx=kw fallback."""
    t = str(title or "").strip()
    if not t:
        return []
    # Remove parenthetical notes and volume markers (use (?<![0-9]) so 2000 is never split as 20 + 00卷)
    t = re.sub(r"[（(][^）)]*[）)]", " ", t)
    t = re.sub(r"(?:第\s*)?(?:(?<![0-9])[0-9]{1,2}|二十|[一二两兩三四五六七八九十上中下]{1,3})\s*[卷冊册部輯辑]", " ", t)
    t = re.sub(r"[卷冊册部輯辑]\s*(?:(?<![0-9])[0-9]{1,2}(?:\s*[-–~至到]\s*[0-9]{1,2})?|二十|[一二两兩三四五六七八九十上中下]{1,3}(?:\s*[-–~至到]\s*[一二两兩三四五六七八九十上中下]{1,3})?)", " ", t)
    t = re.sub(r"\b(?:vol(?:ume)?|pt|part|book|bk)\.?\s*(?:[0-9]{1,2}|xx|xix|xviii|xvii|xvi|xv|xiv|xiii|xii|xi|x|ix|viii|vii|vi|v|iv|iii|ii|i)\b", " ", t, flags=re.I)

    terms: list[str] = []
    # 1. Handle mixed Chinese + 2000 like "透视2000" -> prioritize "透视二千"
    for m in re.finditer(r"([\u4e00-\u9fff]{2,})2000", t):
        for cand in (m.group(1) + "二千", m.group(1)):
            if cand not in terms:
                terms.append(cand)

    # 2. Chinese phrase segments split by punctuation (e.g., 历史中的教会：社会·思想·人物 -> 历史中的教会)
    for seg in re.findall(r"[\u4e00-\u9fff]{2,}", t):
        if seg not in _KW_STOPWORDS and seg not in terms:
            terms.append(seg)

    # 3. English content words (>= 3 chars, excluding stopwords)
    for w in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", t):
        wl = w.lower().strip("'-")
        if len(wl) >= 3 and wl not in _KW_STOPWORDS and wl not in terms:
            terms.append(wl)

    return terms[:max(1, int(max_terms or 6))]



def _clean_title_for_opac(title: str) -> str:
    t = str(title or "").strip()
    t = re.sub(r"[（(]\s*(?:第\s*)?(?:(?<![0-9])[0-9]{1,2}|[一二两兩三四五六七八九十上中下]{1,3})\s*[卷冊册部輯辑]?\s*[）)]", " ", t)
    t = re.sub(r"[卷冊册部輯辑]\s*(?:(?<![0-9])[0-9]{1,2}|二十|[一二两兩三四五六七八九十上中下]{1,3})", " ", t)
    t = re.sub(r"(?:第\s*)?(?:(?<![0-9])[0-9]{1,2}|二十|[一二两兩三四五六七八九十上中下]{1,3})\s*[卷冊册部輯辑]", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" :：-—·.,，;；")
    return _clean_title_for_opac_orig(t)

def _lookup_one(item: dict, include_candidates: bool = False) -> dict:
    _ils_mode = (_get_site_cfg().get("ils_mode") or "koha_opac").strip()
    if _ils_mode != "koha_opac":
        from ils_adapter import lookup_item_via_adapter
        return lookup_item_via_adapter(item, mode=_ils_mode, include_candidates=include_candidates)
    isbn = re.sub(r"[^0-9Xx]", "", str(item.get("isbn") or "")).upper()
    title = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()
    author = re.sub(r"\s+", " ", str(item.get("author") or "")).strip()
    note = re.sub(r"\s+", " ", str(item.get("note") or "")).strip()

    clean_t = _clean_title_for_opac(title)
    t_vars = []
    for base_t in ([clean_t] if clean_t else []) + ([title] if title and title != clean_t else []):
        for zv in _zh_variants(base_t):
            for sv in _spelling_variants(zv):
                if sv not in t_vars:
                    t_vars.append(sv)

    alt_en_titles = []
    m_eq = re.search(r"=\s*([A-Z][A-Za-z0-9'\-:\s]{4,70})", note)
    if m_eq:
        alt_en_titles.append(_clean_title_for_opac(m_eq.group(1)))

    au_toks = _author_tokens(author)
    en_surnames = [w for w in au_toks if re.fullmatch(r"[a-zà-öø-ÿ'\-]{3,}", w)]
    zh_names = [w for w in au_toks if re.search(r"[\u4e00-\u9fff]", w)]
    primary_au = en_surnames[0] if en_surnames else (zh_names[0] if zh_names else "")
    au_vars = _zh_variants(primary_au) if primary_au else []

    q_fb = isbn if len(isbn) in (10, 13) else (t_vars[0] if t_vars else title)
    res = {
        "koha_status": "not_found",
        "call_number": "",
        "item_status": "",
        "koha_url": f"{KOHA_BASE}/cgi-bin/koha/opac-search.pl?q={urllib.parse.quote(q_fb)}",
    }

    def _run_search(qs: str) -> tuple[list[str], str]:
        try:
            u, h = _koha_get(f"{KOHA_BASE}/cgi-bin/koha/opac-search.pl?{qs}")
            m = re.search(r"biblionumber=(\d+)", u)
            if m:
                return [m.group(1)], h
            ids = list(dict.fromkeys(re.findall(r"opac-detail\.pl\?biblionumber=(\d+)", h)))
            return ids[:5 if include_candidates else 4], ""
        except Exception:
            return [], ""

    def _verify_candidate(bid: str, dh: str, check_titles: list[str], exact_isbn: bool = False) -> tuple[float, bool, str, str]:
        if not dh:
            try:
                _, dh = _koha_get(f"{KOHA_BASE}/cgi-bin/koha/opac-detail.pl?biblionumber={bid}")
            except Exception:
                return 0.0, False, "", ""
        rec_title = _extract_koha_record_title(dh)
        if exact_isbn:
            return 1.0, True, dh, rec_title
        best_sim = max((_title_similarity(qt, rec_title) for qt in check_titles if qt), default=0.0)
        norm_page = _norm_compare(re.sub(r"<[^>]+>", " ", dh[:90000]))
        au_hit = False
        for tk in au_toks:
            for tv in _zh_variants(tk):
                if _norm_compare(tv) in norm_page:
                    au_hit = True
                    break
            if au_hit:
                break
        return best_sim, au_hit, dh, rec_title

    best = None
    cand_map = {}
    check_titles = [title, clean_t] + alt_en_titles

    def _record_cand(bid: str, score: float, sim: float, au_hit: bool, dh: str, rec_title: str):
        if not include_candidates:
            return
        prev = cand_map.get(bid)
        if prev is None or score > prev["score"]:
            cand_map[bid] = {
                "biblionumber": bid,
                "title": rec_title or f"Koha Record #{bid}",
                "call_number": _extract_call_numbers(dh),
                "item_status": _extract_item_status(dh),
                "koha_url": f"{KOHA_BASE}/cgi-bin/koha/opac-detail.pl?biblionumber={bid}",
                "score": round(score, 2),
                "sim": round(sim, 2),
                "au_hit": bool(au_hit),
            }

    if len(isbn) in (10, 13):
        ids, h = _run_search(f"idx=nb&q={urllib.parse.quote_plus(isbn)}")
        if ids:
            _, _, dh, rec_t = _verify_candidate(ids[0], h, [title], exact_isbn=True)
            best = (2.0, "matched", ids[0], dh)
            _record_cand(ids[0], 2.0, 1.0, True, dh, rec_t)

    tried_ids = set()
    if not best and t_vars:
        queries = []
        for tv in t_vars[:8]:
            for av in au_vars[:2]:
                queries.append(urllib.parse.urlencode([("idx", "ti"), ("q", tv), ("op", "and"), ("idx", "au"), ("q", av)]))
            queries.append(urllib.parse.urlencode([("idx", "ti"), ("q", tv)]))
        for at in alt_en_titles[:1]:
            if en_surnames:
                queries.append(urllib.parse.urlencode([("idx", "ti"), ("q", at), ("op", "and"), ("idx", "au"), ("q", en_surnames[0])]))
            queries.append(urllib.parse.urlencode([("idx", "ti"), ("q", at)]))

        for qs in list(dict.fromkeys(queries))[:12]:
            ids, h = _run_search(qs)
            for idx_i, bid in enumerate(ids[:4 if include_candidates else 3]):
                if bid in tried_ids:
                    continue
                tried_ids.add(bid)
                sim, au_hit, dh, rec_t = _verify_candidate(bid, h if (idx_i == 0 and h) else "", check_titles)
                if sim >= 0.80 and (au_hit or not au_toks):
                    st_lbl, score = "matched", sim + (0.5 if au_hit else 0.1)
                elif sim >= 0.65 and au_hit:
                    st_lbl, score = "matched", sim + 0.35
                elif sim >= 0.75:
                    st_lbl, score = "uncertain", sim
                elif sim >= 0.55:
                    st_lbl, score = "uncertain", sim - 0.1
                else:
                    if include_candidates and (sim >= 0.32 or (au_hit and sim >= 0.20)):
                        _record_cand(bid, sim + (0.25 if au_hit else 0.0), sim, au_hit, dh, rec_t)
                    continue
                _record_cand(bid, score, sim, au_hit, dh, rec_t)
                if best is None or score > best[0]:
                    best = (score, st_lbl, bid, dh)
            if best and best[1] == "matched" and best[0] >= 1.3:
                break

    # Tier 4: Keyword fallback (idx=kw) when title index fails or single rematch needs candidates
    if (not best or (include_candidates and best[1] != "matched")) and (title or alt_en_titles):
        kw_queries = []
        for src_t in ([title] + alt_en_titles)[:2]:
            kw_core = _extract_kw_terms(src_t, max_terms=4)
            if not kw_core:
                continue
            for zv in _zh_variants(kw_core)[:2]:
                if primary_au:
                    kw_queries.append(urllib.parse.urlencode([("idx", "kw"), ("q", f"{zv} {primary_au}")]))
                kw_queries.append(urllib.parse.urlencode([("idx", "kw"), ("q", zv)]))
        for qs in list(dict.fromkeys(kw_queries))[:3]:
            ids, h = _run_search(qs)
            for idx_i, bid in enumerate(ids[:4 if include_candidates else 2]):
                if bid in tried_ids:
                    continue
                tried_ids.add(bid)
                sim, au_hit, dh, rec_t = _verify_candidate(bid, h if (idx_i == 0 and h) else "", check_titles)
                if sim >= 0.80 and (au_hit or not au_toks):
                    st_lbl, score = "matched", sim + (0.45 if au_hit else 0.05)
                elif sim >= 0.65 and au_hit:
                    st_lbl, score = "matched", sim + 0.30
                elif sim >= 0.55:
                    st_lbl, score = "uncertain", sim - 0.1
                else:
                    if include_candidates and (sim >= 0.28 or (au_hit and sim >= 0.18)):
                        _record_cand(bid, sim + (0.25 if au_hit else 0.0), sim, au_hit, dh, rec_t)
                    continue
                _record_cand(bid, score, sim, au_hit, dh, rec_t)
                if best is None or score > best[0]:
                    best = (score, st_lbl, bid, dh)
            if best and best[1] == "matched" and best[0] >= 1.25:
                break

    if best:
        _, status, bid, dh = best
        res["koha_status"] = status
        res["koha_url"] = f"{KOHA_BASE}/cgi-bin/koha/opac-detail.pl?biblionumber={bid}"
        res["call_number"] = _extract_call_numbers(dh)
        res["item_status"] = _extract_item_status(dh)
    if include_candidates:
        res["koha_candidates"] = sorted(cand_map.values(), key=lambda x: x["score"], reverse=True)[:5]
        if isinstance(res.get("koha_candidates"), list):
            res["koha_candidates"].sort(key=lambda x: (-_title_similarity(title, str(x.get("title") or "")), str(x.get("title") or "")))
    return res


def match_koha_items(items: list[dict]) -> list[dict]:
    out = [dict(x) for x in (items or [])[:120]]
    if not out:
        return out
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(_lookup_one, it): idx for idx, it in enumerate(out)}
        try:
            for f in concurrent.futures.as_completed(futs, timeout=300):
                idx = futs[f]
                try:
                    out[idx].update(f.result(timeout=10))
                except Exception:
                    pass
        except concurrent.futures.TimeoutError:
            pass
    for it in out:
        it.setdefault("koha_status", "not_found")
        it.setdefault("call_number", "")
        it.setdefault("item_status", "")
        it.setdefault("koha_url", KOHA_BASE)
    return out


def _read_docx_xml_text(path: Path) -> str:
    ns_w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    lines = []
    with zipfile.ZipFile(path) as z:
        xml_bytes = z.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    for p in root.iter(f"{ns_w}p"):
        txt = "".join(t.text or "" for t in p.iter(f"{ns_w}t"))
        txt = re.sub(r"\s+", " ", txt).strip()
        if txt:
            lines.append(txt)
    return "\n".join(lines)


def _read_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        reader = PdfReader(str(path))
        pages = []
        for p in reader.pages[:45]:
            t = p.extract_text() or ""
            cleaned = [ln for ln in t.splitlines() if not re.fullmatch(r"\s*\d{1,3}\s*", ln)]
            pages.append("\n".join(cleaned))
        return "\n\n".join(pages)
    if ext == ".docx":
        return _read_docx_xml_text(path)
    if ext == ".txt":
        return path.read_text(encoding="utf-8", errors="ignore")
    raise ValueError(f"Unsupported file type: {ext} (supports PDF, DOCX, TXT)")


def _select_bib_sections(raw_text: str) -> list[tuple[str, str]]:
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw_text.splitlines()]
    lines = [ln for ln in lines if ln and not re.fullmatch(r"\d{1,3}", ln)]
    full = "\n".join(lines)

    bib_hdr_re = re.compile(
        r"(?m)^(?:\d{1,2}[.)、\s]*)?(?:course\s+bibliography|selected\s+bibliography|bibliography|references?|"
        r"further\s+reading|recommended\s+reading|reading\s+list|senarai\s+rujukan|bahan\s+rujukan|rujukan|bibliografi|"
        r"kepustakaan|bahan\s+bacaan|参考书目|參考書目|参考书籍|參考書籍|主要参考书|其他参考书|其他參考書|"
        r"指定阅读\s*/\s*参考|指定閱讀\s*/\s*參考|参考资料|參考資料)(?:\s*[:：]?\s*$|\s+(?:指定阅读|指定閱讀|主要|参考|參考))",
        re.I,
    )
    bib_matches = list(bib_hdr_re.finditer(full))
    if not bib_matches:
        return [("Full syllabus (extract ONLY purchasable books/textbooks; completely ignore objectives, schedules, dates, assignments, websites, articles)", full)]

    sections = []
    first_bib_pos = bib_matches[0].start()
    front = full[:first_bib_pos].strip()

    front_book_kw = re.search(
        r"(?:主要课本|主要課本|指定阅读|指定閱讀|辅助课本|輔助課本|教科书|教科書|教材|"
        r"required\s+text|required\s+read|textbook|assigned\s+read|buku\s+teks|bacaan\s+wajib)",
        front,
        re.I,
    )
    if front_book_kw:
        s = max(0, front_book_kw.start() - 120)
        sections.append(("Front textbook/assigned reading block (extract ONLY purchasable books; ignore schedules, rubrics, movies, websites)", front[s : s + 4200]))

    tail = full[first_bib_pos:]
    end_after_bib = re.search(
        r"(?m)^(?:课程规划|課程規劃|课程编排|課程編排|教学进度|教學進度|course\s+schedule|weekly\s+schedule|jadual\s+kuliah|jadual\s+kursus)\s*[:：]?\s*$",
        tail[30:],
        re.I,
    )
    if end_after_bib:
        tail = tail[: 30 + end_after_bib.start()].strip()
    sections.append(("Bibliography / Reference list section (extract EVERY purchasable book without omitting any; exclude websites, journal articles, online posts)", tail))
    return sections


def _chunk_text_lines(text: str, max_chars: int = 3800) -> list[str]:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(text) <= max_chars:
        return [text]
    chunks, cur, cur_len = [], [], 0
    for ln in lines:
        if cur and cur_len + len(ln) + 1 > max_chars:
            chunks.append("\n".join(cur))
            overlap = cur[-2:] if len(cur) >= 2 else cur[-1:]
            cur = list(overlap)
            cur_len = sum(len(x) + 1 for x in cur)
        cur.append(ln)
        cur_len += len(ln) + 1
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def _extract_cf_text(data: dict) -> str:
    res = data.get("result")
    if isinstance(res, dict):
        choices = res.get("choices")
        if isinstance(choices, list) and choices:
            msg = choices[0].get("message") or {}
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content
        resp = res.get("response")
        if isinstance(resp, dict):
            return json.dumps(resp, ensure_ascii=False)
        if isinstance(resp, str) and resp.strip():
            return resp
    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        content = (choices[0].get("message") or {}).get("content")
        if isinstance(content, str) and content.strip():
            return content
    return ""


def _parse_json_robust(raw_str: str) -> dict:
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", str(raw_str or "").strip())
    cleaned = re.sub(r"<think>.*?</think>", "", cleaned, flags=re.S | re.I).strip()
    m = re.search(r"\{.*\}", cleaned, re.S)
    blob = m.group(0) if m else cleaned
    try:
        return json.loads(blob)
    except Exception:
        blob2 = re.sub(r",\s*([}\]])", r"\1", blob)
        return json.loads(blob2)


def _call_gemini_ai(system_prompt: str, user_prompt: str, api_key: str) -> tuple[dict, str]:
    errs = []
    now = time.time()
    for model, t_out in GEMINI_MODELS:
        with _COOLDOWN_LOCK:
            if _GEMINI_MODEL_COOLDOWN.get(model, 0) > now:
                continue
        body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "maxOutputTokens": 16384,
                "thinkingConfig": {"thinkingLevel": "low"},
            },
        }
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            data=payload,
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=t_out) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            cands = data.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
            txt = "\n".join(
                p.get("text", "") for p in parts
                if isinstance(p, dict) and not p.get("thought") and p.get("text")
            ).strip()
            if not txt:
                errs.append(f"gemini/{model}: empty response")
                continue
            parsed = _parse_json_robust(txt)
            if isinstance(parsed, dict):
                return parsed, f"gemini/{model}"
        except urllib.error.HTTPError as e:
            eb = ""
            try:
                eb = e.read().decode("utf-8", errors="ignore")[:180]
            except Exception:
                pass
            errs.append(f"gemini/{model}: HTTP {e.code} {eb}")
            if e.code == 429:
                with _COOLDOWN_LOCK:
                    _GEMINI_MODEL_COOLDOWN[model] = time.time() + 65
                time.sleep(1.2)
            elif e.code in (401, 403):
                break
        except Exception as e:
            errs.append(f"gemini/{model}: {e}")
    raise RuntimeError("; ".join(errs) or "Gemini AI unavailable")


def _get_cf_accounts() -> list[tuple[str, str, str]]:
    accts = []
    for suffix, tag in (("_2", "cf2"), ("_3", "cf3"), ("", "cf1")):
        aid = os.getenv(f"CF_ACCOUNT_ID{suffix}", "").strip()
        tok = os.getenv(f"CF_API_TOKEN{suffix}", "").strip()
        if aid and tok:
            accts.append((aid, tok, tag))
    return accts


def _call_cf_ai(system_prompt: str, user_prompt: str) -> tuple[dict, str]:
    accts = _get_cf_accounts()
    if not accts:
        raise RuntimeError("No Cloudflare credentials configured")
    errs = []
    now = time.time()
    for aid, tok, tag in accts:
        with _COOLDOWN_LOCK:
            if _CF_COOLDOWN.get(tag, 0) > now:
                errs.append(f"{tag}: cooldown after 429")
                continue
        for model, t_out, extra in CF_MODELS:
            body = {
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.0,
            }
            body.update(extra)
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                f"https://api.cloudflare.com/client/v4/accounts/{aid}/ai/run/{model}",
                data=payload,
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=t_out) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                raw_txt = _extract_cf_text(data)
                if not raw_txt:
                    errs.append(f"{tag}/{model}: empty response")
                    continue
                parsed = _parse_json_robust(raw_txt)
                if isinstance(parsed, dict):
                    return parsed, f"{tag}/{model.split('/')[-1]}"
            except urllib.error.HTTPError as e:
                eb = ""
                try:
                    eb = e.read().decode("utf-8", errors="ignore")[:160]
                except Exception:
                    pass
                errs.append(f"{tag}/{model.split('/')[-1]}: HTTP {e.code} {eb}")
                if e.code == 429:
                    with _COOLDOWN_LOCK:
                        _CF_COOLDOWN[tag] = time.time() + 600
                    break
            except Exception as e:
                errs.append(f"{tag}/{model.split('/')[-1]}: {e}")
    raise RuntimeError("; ".join(errs[:3]) or "Cloudflare AI call failed")


def _call_any_ai(system_prompt: str, user_prompt: str) -> tuple[dict, str]:
    errs = []
    g_key = os.getenv("GEMINI_API_KEY", "").strip()
    if g_key:
        try:
            return _call_gemini_ai(system_prompt, user_prompt, g_key)
        except Exception as e:
            errs.append(str(e))
    try:
        return _call_cf_ai(system_prompt, user_prompt)
    except Exception as e:
        errs.append(str(e))
    raise RuntimeError(" | ".join(errs))


_SYSTEM_PROMPT = """You are a senior theological seminary acquisitions librarian extracting ONLY purchasable physical books and e-books from multilingual course syllabi (Chinese, English, Malay/Indonesian).

Return ONLY a valid JSON object with exact keys: "required", "assigned", "recommended".
Each key maps to a JSON array of objects:
{"title":"","author":"","publisher":"","year":"","isbn":"","note":""}

STRICT INCLUSION POLICY (PURCHASABLE BOOKS ONLY):
1. INCLUDE ONLY standalone books, textbooks, Bible commentaries, theological monographs, edited book volumes, reference dictionaries, and encyclopedias that a library can purchase and catalog.
   - If a syllabus cites a chapter/entry inside an edited book, commentary, or Bible dictionary (e.g. Dunn in 《21世纪保罗书信辞典》 or Fitzmyer in The New Jerome Biblical Commentary), INCLUDE the parent book title in "title" and mention the chapter/entry in "note".
2. STRICTLY EXCLUDE ALL NON-BOOKS (NEVER output any of these):
   - Websites, URLs, online study tools, apps (e.g. gntreader.com, biblehub.com, biblearchaeology.org).
   - Journal articles / periodicals (e.g. 《山道期刊》, Journal of..., entries with Vol./No./Issue/DOI).
   - Online blog posts, web articles, unpublished theses/dissertations, course handouts/lecture notes (Nota Kuliah / 讲义).
   - Movies, films, YouTube videos, podcasts (e.g. The Shack / 陋室).
   - Course descriptions, learning objectives (e.g. Malay "Memperkenalkan...", "Menjelaskan...", Chinese "课程目的..."), weekly schedules, dates (e.g. 14/01, 22/04), assignment instructions, or bare publisher/edition fragments (e.g. "9th ed", "Fourth Edition", "Westminster John Knox Press, 2002.").
3. ZERO BOOK OMISSIONS: Extract EVERY SINGLE legitimate purchasable book in the input chunk without skipping any. Keep distinct books even if multiple authors share the same short title (e.g. several commentaries titled "Romans" or "罗马书").
4. RESOLVE DITTO MARKS & FULL NAMES:
   - Replace "______", "________", or "---" with the full author name from the immediately preceding book entry.
   - Keep full author names intact (never split "Bullock, C. Hassell." or "Sanders, J. Oswald." into title).
5. CLEAN FIELDS:
   - "title": Clean book title without 《》 or outer quotes.
   - "author": Full author/editor name(s).
   - "publisher": ONLY the publisher name (e.g. "基道", "校园书房", "Eerdmans", "美国麦种传道会"). NEVER put "中译", "中譯", "上下册", or city/country names (香港, 台北, Grand Rapids, South Pasadena) in "publisher".
   - "year": 4-digit publication year.
   - "note": Original English title after "=", series name, edition, volume, "***" marker, or assigned chapters/pages."""



def _rule_extract_bib_items(sections: list[tuple[str, str]]) -> dict:
    """Deterministic zero-AI parser when no GEMINI_API_KEY or Cloudflare AI key is configured."""
    out = {"required": [], "assigned": [], "recommended": []}
    for cat, block in sections:
        target_key = cat if cat in out else "recommended"
        for raw_ln in str(block or "").splitlines():
            ln = re.sub(r"^[\s\-*•·\d\.\)\(]+", "", raw_ln).strip()
            if len(ln) < 8 or len(ln) > 420:
                continue
            if _looks_like_non_book(ln):
                continue
            isbn_m = re.search(r"(?:ISBN(?:-1[03])?:?\s*)?(97[89][-\s]?[0-9][-\s0-9]{8,14}[0-9X]|[0-9][-\s0-9]{8,11}[0-9X])", ln, re.I)
            isbn_val = re.sub(r"[^0-9X]", "", isbn_m.group(1).upper()) if isbn_m else ""
            yr_m = re.search(r"\b(19[5-9]\d|20[0-2]\d)\b", ln)
            yr_val = yr_m.group(1) if yr_m else ""
            # Split common "Author (Year). Title. Publisher." or "Author, Title (Publisher, Year)" patterns
            clean_entry = re.sub(r"ISBN(?:-1[03])?:?\s*[0-9Xx\-\s]+", "", ln, flags=re.I).strip(" .,;")
            parts = [p.strip() for p in re.split(r"\.(?=\s+[A-Z\u4e00-\u9fff《])", clean_entry) if p.strip()]
            if len(parts) >= 2:
                author_val = parts[0][:120]
                title_val = parts[1].strip("《》\"\'")[:220]
                pub_val = _clean_publisher_val(parts[2]) if len(parts) >= 3 else ""
            else:
                author_val = ""
                title_val = clean_entry.strip("《》\"\'")[:220]
                pub_val = ""
            if len(title_val) >= 3:
                out[target_key].append({
                    "title": title_val,
                    "author": author_val,
                    "publisher": pub_val,
                    "year": yr_val,
                    "isbn": isbn_val,
                    "note": "Rule-parsed (No AI)",
                })
    for k in out:
        out[k] = dedup_bib_items(out[k])
    return out

def extract_course_bib(file_path: Path, force: bool = False) -> dict:
    if not file_path.is_file():
        return {"ok": False, "error": "Syllabus file not found on server."}

    st = file_path.stat()
    cache_key = f"{file_path.name}:{st.st_size}:{int(st.st_mtime)}"
    with _CACHE_LOCK:
        cache = _load_cache()
        if not force and cache_key in cache:
            return cache[cache_key]

    try:
        raw_text = _read_text(file_path)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    if len(raw_text.strip()) < 30:
        return {"ok": False, "error": "No readable text found (file may be a scanned image PDF)."}

    sections = _select_bib_sections(raw_text)
    merged_raw = {"required": [], "assigned": [], "recommended": []}
    ai_used, ai_model_used, ai_errors = False, "", []
    has_any_key = bool(os.getenv("GEMINI_API_KEY", "").strip() or _get_cf_accounts())

    if has_any_key:
        for sec_hint, sec_text in sections:
            chunks = _chunk_text_lines(sec_text, max_chars=3800)
            for c_idx, chunk in enumerate(chunks, 1):
                user_prompt = (
                    f"Section context: {sec_hint} (Chunk {c_idx}/{len(chunks)}).\n"
                    "Return JSON containing ONLY purchasable books from this text:\n\n"
                    + chunk
                )
                try:
                    parsed, used_m = _call_any_ai(_SYSTEM_PROMPT, user_prompt)
                    ai_used = True
                    ai_model_used = used_m
                    for k in ("required", "assigned", "recommended"):
                        vals = parsed.get(k)
                        if isinstance(vals, list):
                            merged_raw[k].extend(vals)
                    time.sleep(0.8)
                except Exception as e:
                    ai_errors.append(str(e))

    res = {
        "ok": True,
        "required": [],
        "assigned": [],
        "recommended": [],
        "ai_used": ai_used,
        "ai_model": ai_model_used,
        "ai_error": "; ".join(ai_errors[:2]),
    }

    seen_exact = set()
    seen_priority_ta = set()
    last_good_author = ""

    for key in ("required", "assigned", "recommended"):
        for it in (merged_raw.get(key) or []):
            if not isinstance(it, dict):
                continue
            title = re.sub(r"\s+", " ", str(it.get("title") or "")).strip(' 《》"“”\'')
            author = re.sub(r"\s+", " ", str(it.get("author") or "")).strip(" ：:·")
            if re.fullmatch(r"[_—–\-]{2,}", author) and last_good_author:
                author = last_good_author
            elif author and not re.fullmatch(r"[_—–\-]{2,}", author):
                last_good_author = author

            pub = _clean_publisher_val(it.get("publisher") or "")
            yr_m = re.search(r"\b((?:19|20)\d{2})\b", str(it.get("year") or ""))
            year = yr_m.group(1) if yr_m else ""
            isbn = re.sub(r"[^0-9Xx]", "", str(it.get("isbn") or "")).upper()
            note = re.sub(r"\s+", " ", str(it.get("note") or "")).strip()

            if _looks_like_non_book(title, author, pub, note):
                continue

            t_key = re.sub(r"[\W_]+", "", _norm_compare(re.sub(r"[（(][^）)]*[）)]", "", title)))[:42]
            au_toks = _author_tokens(author)
            au_key = au_toks[0][:18] if au_toks else ""
            if not t_key:
                continue

            exact_k = (t_key, au_key, year)
            ta_k = (t_key, au_key)
            if exact_k in seen_exact:
                continue
            if key == "recommended" and ta_k in seen_priority_ta:
                continue
            seen_exact.add(exact_k)
            if key in ("required", "assigned"):
                seen_priority_ta.add(ta_k)

            res[key].append({
                "title": title,
                "author": author,
                "publisher": pub,
                "year": year,
                "isbn": isbn,
                "note": note,
                "koha_status": "",
                "call_number": "",
                "item_status": "",
                "koha_url": "",
            })

    flat = []
    for k, lbl in (("required", "Required"), ("assigned", "Assigned / Red-Spot"), ("recommended", "Recommended")):
        for x in res[k]:
            y = dict(x); y["_category"] = lbl; flat.append(y)
    deduped = dedup_bib_items(flat)
    res["required"], res["assigned"], res["recommended"] = [], [], []
    lbl_to_k = {"Required": "required", "Assigned / Red-Spot": "assigned", "Recommended": "recommended"}
    for x in deduped:
        k = lbl_to_k.get(x.pop("_category", ""), "recommended")
        res[k].append(x)

    if ai_used:
        with _CACHE_LOCK:
            cache = _load_cache()
            cache[cache_key] = res
            _save_cache(cache)
    return res


def _clean_instructor_name(raw: str) -> str:
    s = (raw or "").strip(" _—–-:\t\r\n")
    s = re.sub(r"_{2,}", " ", s).strip()
    if not s:
        return ""
    s = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "", s)
    s = re.sub(r"\(?\+?\d[\d\s\-()]{6,}\)?", "", s)
    s = re.sub(r"[（(]\s*[）)]", "", s)
    s = re.sub(r"[（(]\s*(?:博士|牧师|牧師|传道|傳道|教授|Ph\.?D\.?|D\.?Min\.?|Th\.?D\.?|Th\.?M\.?|M\.?Th\.?|M\.?Div\.?|Ed\.?D\.?|M\.?A\.?|B\.?D\.?|D\.?Miss\.?)\s*[)）]", "", s, flags=re.I)
    s = re.sub(
        r"\b(?:Revd?\.?|Rev\.?|Dr\.?|Prof\.?|Assoc\.?\s*Prof\.?|Ps\.?|Pr\.?|Pastor|Mr\.?|Mrs\.?|Ms\.?|Mdm\.?|Pdt\.?|Pst\.?)\s+",
        "",
        s,
        flags=re.I,
    )
    s = re.sub(r"(?:牧师|牧師|博士|教授|传道|傳道|长老|長老|老师|老師|讲师|講師)+", "", s)
    s = re.sub(r"\b(?:Ph\.?D\.?|D\.?Min\.?|Th\.?D\.?|M\.?Th\.?|M\.?Div\.?)\b", "", s, flags=re.I)
    s = re.sub(r"[;,|]+$", "", s).strip(" :-–—·	")
    s = re.sub(r"\s{2,}", " ", s).strip()
    if len(s) > 65 or len(s) < 2:
        return ""
    if re.search(r"\b(email|handphone|office|hours|syllabus|course|credit|semester|room|venue|date|monday|tuesday|wednesday|thursday|friday|saturday|sunday|will|shall|please|submit)\b", s, re.I):
        return ""
    return s


def _extract_instructor_from_text(head_text: str) -> str:
    if not head_text:
        return ""
    lbl = r"(?:Lecturer|Instructor|Facilitator|Course\s*Coordinator|Taught\s*by|Teacher|Professor|Pensyarah|Pengajar|Fasilitator|授课讲师|授課講師|授课教师|授課教師|讲师|講師|教师|教師|老师|老師)"
    # 同行 "Label: Name"
    for m in re.finditer(rf"(?m)^[ \t•\-*]*{lbl}[ \t]*[:：\t][ \t]*([^\n]{{2,80}})$", head_text, re.I):
        cand = _clean_instructor_name(m.group(1))
        if cand:
            return cand
    # 換行或表格 "Label\nName"
    for m in re.finditer(rf"(?m)^[ \t]*{lbl}[ \t]*[:：]?[ \t]*\n+[ \t]*([^\n]{{2,70}})$", head_text, re.I):
        cand = _clean_instructor_name(m.group(1))
        if cand:
            return cand
    # 內文括號附 stm2 電郵的姓名，例如 "李慧仪(library@example.edu)"
    for m in re.finditer(r"(?m)^[ \t]*([\u4e00-\u9fff]{2,5}|[A-Z][a-z]+(?:\s+[A-Z][a-z.]+){1,4})\s*[（(][\w.+-]+@stm2?\.edu\.my[)）]", head_text):
        cand = _clean_instructor_name(m.group(1))
        if cand:
            return cand
    return ""


def _match_known_lecturer(head_text: str, init_code: str) -> str:
    import sqlite3
    db_path = Path(os.getenv("DB_PATH", "/app/data/syllabus.db"))
    if not db_path.is_file():
        return ""
    try:
        conn = sqlite3.connect(db_path)
        lects = [r[0].strip() for r in conn.execute("SELECT name FROM lecturers ORDER BY LENGTH(name) DESC").fetchall() if r[0] and r[0].strip()]
        code_map = {}
        for r in conn.execute("SELECT UPPER(TRIM(instructor_code)), TRIM(instructor) FROM courses WHERE TRIM(COALESCE(instructor_code,''))!='' AND TRIM(COALESCE(instructor,''))!=''").fetchall():
            code_map[r[0]] = r[1]
        conn.close()
    except Exception:
        return ""

    # 1. 先比對資料庫既有的 instructor_code
    if init_code and init_code.upper() in code_map:
        return code_map[init_code.upper()]

    # 2. 比對前段內文是否直接出現已知講師全名
    sample = head_text[:2800]
    sample_low = sample.lower()
    for name in lects:
        if len(name) < 2:
            continue
        if any("\u4e00" <= ch <= "\u9fff" for ch in name):
            if name in sample:
                return name
        else:
            if len(name) >= 5 and re.search(rf"\b{re.escape(name.lower())}\b", sample_low):
                return name

    # 3. 用檔名縮寫（如 CSF / TEY / CTS）反查英文名字首字母
    if init_code and 2 <= len(init_code) <= 4 and init_code.isalpha():
        ic = init_code.upper()
        cands = []
        for name in lects:
            words = re.findall(r"[A-Za-z]+", name)
            if len(words) >= 2:
                initials = "".join(w[0].upper() for w in words)
                if initials == ic or (len(ic) == 2 and (words[0][0] + words[-1][0]).upper() == ic):
                    cands.append(name)
        if len(cands) == 1:
            return cands[0]
    return ""


def extract_syllabus_metadata(file_path: Path, orig_filename: str = "") -> dict:
    """從課綱前段內文與檔名自動辨識年份、學期、部門/語系、學程、課號、課名與授課教師。"""
    fname = (orig_filename or file_path.name or "").strip()
    raw_text = ""
    try:
        raw_text = _read_text(file_path)
    except Exception:
        raw_text = ""

    head_text = re.sub(r"\n{3,}", "\n\n", raw_text).strip()[:4500]
    info = {
        "year": None,
        "semester": "",
        "department": "",
        "programme": "",
        "course_code": "",
        "course_title": "",
        "instructor": "",
        "instructor_code": "",
    }

    # 先從檔名與前段文字做規則式初篩（作為 AI 備援）
    combined_hint = f"{fname}\n{head_text[:1500]}"
    ym = re.search(r"\b(20[1-3]\d)\b", combined_hint)
    if ym:
        info["year"] = int(ym.group(1))

    if re.search(r"(2nd\s*sem|sem(?:ester)?\s*2|第二學期|第二学期|下學期|下学期|semester\s*ii\b)", combined_hint, re.I):
        info["semester"] = "2nd Semester"
    elif re.search(r"(year\s*end\s*break|intensive|年終|年终|假期密集)", combined_hint, re.I):
        info["semester"] = "Year End Break"
    elif re.search(r"(1st\s*sem|sem(?:ester)?\s*1|第一學期|第一学期|上學期|上学期|semester\s*i\b)", combined_hint, re.I):
        info["semester"] = "1st Semester"

    for cm in re.finditer(r"\b([A-Z]{2,4}\s*-?\s*\d{3,4}[A-Z]?)\b", combined_hint):
        cand_code = re.sub(r"\s+", "", cm.group(1)).upper()
        if re.match(r"^(?:AD|BC)\d+$", cand_code):
            continue
        info["course_code"] = cand_code
        break

    # 從檔名尾端抓可能的講師縮寫（如 _CSF, _TEY, _SN, _EP, _DN-CT）
    stem_raw = Path(fname).stem
    m_ic = re.search(r"[ _-]([A-Z]{2,4}(?:-[A-Z]{2,4})?)$", stem_raw)
    if m_ic and m_ic.group(1) not in ("STM", "PDF", "DOC", "TEE", "CTS", "BM", "EN", "ZH", "REV", "FINAL", "NEW"):
        info["instructor_code"] = m_ic.group(1)

    # 本地規則先抓內文授課教師
    local_inst = _extract_instructor_from_text(head_text)
    if local_inst:
        info["instructor"] = local_inst

    # 偵測語言/部門線索
    cjk_count = len(re.findall(r"[\u4e00-\u9fff]", head_text[:1200]))
    tamil_count = len(re.findall(r"[\u0b80-\u0bff]", head_text[:1200]))
    if re.search(r"\bTEE\b", combined_hint, re.I):
        if cjk_count >= 15:
            info["department"] = "tee_zh"
        elif tamil_count >= 10:
            info["department"] = "tee_ta"
        elif re.search(r"\b(kursus|semester|pengajian|pensyarah|sinopsis|rujukan)\b", head_text[:1200], re.I):
            info["department"] = "tee_ms"
        else:
            info["department"] = "tee_en"
    elif re.search(r"\b(MTh|DMin|Postgraduate|Graduate\s*School)\b", combined_hint, re.I):
        info["department"] = "grad"
    elif cjk_count >= 25:
        info["department"] = "tee_zh"
    elif tamil_count >= 15:
        info["department"] = "tee_ta"
    elif re.search(r"\b(kursus|pensyarah|sinopsis|rujukan)\b", head_text[:1200], re.I):
        info["department"] = "tee_ms"

    aid = os.getenv("CF_ACCOUNT_ID", "").strip()
    tok = os.getenv("CF_API_TOKEN", "").strip()
    if aid and tok and (head_text or fname):
        prompt = f"""Extract course syllabus metadata from the filename and syllabus header text below.
Return ONLY a valid JSON object with these exact keys:
{{
  "year": 2024,
  "semester": "1st Semester",
  "department": "registry",
  "programme": "BD",
  "course_code": "BNT1200",
  "course_title": "Introduction to New Testament",
  "instructor": "Full Name without honorifics like Rev/Dr/Prof",
  "instructor_code": ""
}}

Rules:
- "year": integer 4-digit academic year (e.g., 2023, 2024, 2025) or null if unknown.
- "semester": MUST be one of "1st Semester", "2nd Semester", "Year End Break", or "".
- "department": MUST be one of:
  - "registry" (English on-campus programmes: DipCM, BTh, BD, MDiv, MCS)
  - "grad" (Postgraduate programmes: MTh, DMin)
  - "tee_en" (TEE English)
  - "tee_zh" (Chinese / 中文課程)
  - "tee_ms" (Bahasa Melayu / BM課程)
  - "tee_ta" (Tamil課程)
- "programme": comma-separated programme codes if mentioned (e.g., "DipCM, BTh, BD, MDiv", "MTh", "TEE"), or "".
- "course_code": alphanumeric code like "BNT1200" or "OT201", or "".
- "course_title": clean course title without course code prefix or leading date.
- "instructor": lecturer name(s) separated by comma, strip titles like Rev., Dr., Prof., Ps., Pastor, Revd.

Filename: {fname}
Syllabus Text:
{head_text}
"""
        try:
            ai_res = _call_cf_ai(prompt, aid, tok)
            if isinstance(ai_res, dict):
                yr_v = ai_res.get("year")
                if yr_v and str(yr_v).isdigit() and 2000 <= int(yr_v) <= 2040:
                    info["year"] = int(yr_v)
                sem_v = str(ai_res.get("semester") or "").strip()
                if sem_v in ("1st Semester", "2nd Semester", "Year End Break"):
                    info["semester"] = sem_v
                dept_v = str(ai_res.get("department") or "").strip()
                if dept_v in ("registry", "tee_en", "tee_zh", "tee_ms", "tee_ta", "grad"):
                    info["department"] = dept_v
                for k in ("programme", "course_code", "course_title", "instructor", "instructor_code"):
                    val = str(ai_res.get(k) or "").strip()
                    if val and val.lower() not in ("null", "none", "unknown", "n/a"):
                        if k == "instructor":
                            cleaned = _clean_instructor_name(val)
                            if cleaned:
                                info[k] = cleaned
                        else:
                            info[k] = val
        except Exception:
            pass

    # 若仍未抓到教師，嘗試比對資料庫既有名單或縮寫
    if not info["instructor"]:
        matched = _match_known_lecturer(head_text, info["instructor_code"])
        if matched:
            info["instructor"] = matched

    if not info["course_title"]:
        stem = Path(fname).stem
        stem = re.sub(r"^20[1-3]\d[-_.]\d{1,2}[-_.]\d{1,2}[_\s-]*", "", stem)
        stem = re.sub(r"^(20[1-3]\d[_\s-]*)?(S[12]|Sem\s*[12]|1st|2nd)?[_\s-]*", "", stem, flags=re.I)
        if info["course_code"]:
            stem = re.sub(re.escape(info["course_code"]), "", stem, flags=re.I)
        if info["instructor_code"]:
            stem = re.sub(rf"[_\s-]+{re.escape(info['instructor_code'])}$", "", stem)
        info["course_title"] = re.sub(r"[_-]+", " ", stem).strip() or Path(fname).stem

    if not info["department"]:
        info["department"] = "registry"

    return info
_SINGLE_REPARSE_PROMPT = """You are a senior theological seminary cataloger cleaning ONE single bibliography entry so it can be matched accurately against a Koha OPAC library catalogue.
Return ONLY a valid JSON object with exact keys:
{"title":"","author":"","publisher":"","year":"","isbn":"","note":""}

Rules:
1. Clean OCR/formatting noise, remove numbering (e.g. "1.", "[Week 3]", "Required:"), and strip 《》 or outer quotes from "title".
2. Put ONLY the clean book title in "title" (never include author, publisher, or page numbers in "title").
3. Put full author/editor name(s) in "author".
4. Put ONLY the publisher name in "publisher" (no city/country/translation labels).
5. Put 4-digit year in "year" and 10 or 13-digit ISBN (digits/X only) in "isbn".
6. If an English original title or alternate title appears (e.g. after "=" or in parentheses), put "= English Title" in "note" along with edition/volume/week remarks."""


def reparse_and_match_single(item: dict, mode: str = "koha_only", raw_text: str = "") -> dict:
    """Single-entry edit, optional AI re-parse, and live Koha OPAC rematch with top candidates."""
    out = dict(item or {})
    for k in ("title", "author", "publisher", "year", "isbn", "note"):
        out[k] = re.sub(r"\s+", " ", str(out.get(k) or "")).strip()

    raw_clean = re.sub(r"\s+", " ", str(raw_text or "")).strip()
    ai_used = False
    ai_model = ""
    ai_error = ""

    if mode == "ai_and_koha":
        if not raw_clean:
            parts = [out.get("author"), out.get("title"), out.get("publisher"), out.get("year")]
            if out.get("isbn"):
                parts.append(f"ISBN: {out['isbn']}")
            if out.get("note"):
                parts.append(out["note"])
            raw_clean = " | ".join(p for p in parts if p)
        if raw_clean:
            try:
                parsed, used_m = _call_any_ai(
                    _SINGLE_REPARSE_PROMPT,
                    f"Clean and extract structured book fields from this single bibliography entry:\n\n{raw_clean}",
                )
                if isinstance(parsed, dict):
                    if not parsed.get("title"):
                        for lk in ("required", "assigned", "recommended", "items"):
                            if isinstance(parsed.get(lk), list) and parsed[lk] and isinstance(parsed[lk][0], dict):
                                parsed = parsed[lk][0]
                                break
                    if str(parsed.get("title") or "").strip():
                        ai_used = True
                        ai_model = used_m
                        for k in ("title", "author", "publisher", "year", "isbn", "note"):
                            v = re.sub(r"\s+", " ", str(parsed.get(k) or "")).strip()
                            if k == "publisher":
                                v = _clean_publisher_val(v)
                            if v or k == "title":
                                out[k] = v
            except Exception as e:
                ai_error = str(e)[:180]
    else:
        if not out.get("title") and raw_clean:
            out["title"] = raw_clean

    koha_res = _lookup_one(out, include_candidates=True)
    out.update(koha_res)
    out["manual_edited"] = True
    return {
        "item": out,
        "ai_used": ai_used,
        "ai_model": ai_model,
        "ai_error": ai_error,
    }
