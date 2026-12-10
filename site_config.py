import os
import sqlite3
import time
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent / "data" / "syllabus.db"

DEFAULTS = {
    "institution_name": "Theological Seminary",
    "library_name": "Seminary Library",
    "portal_title": "Course Outline & Reserve System",
    "public_base_url": "",
    "opac_url": "",
    "recommend_url": "",
    "contact_email": "library@example.edu",
    "contact_cc": "",
    "mail_from": "noreply@example.edu",
    "logo_url": "",
    "copyright_notice": "",
    "ils_mode": "koha_opac",
    "mail_mode": "digest",
    "enabled_languages": "en,zh,ms",
    "custom_semesters": "1st Semester,2nd Semester,Year End Break",
    "enable_lecturer_code": "0",
    "enable_credits": "0",
    "allow_public_download": "0",
}

BOOL_KEYS = {"enable_lecturer_code", "enable_credits", "allow_public_download"}

ENV_MAP = {
    "institution_name": "SITE_INSTITUTION_NAME",
    "library_name": "SITE_LIBRARY_NAME",
    "portal_title": "SITE_PORTAL_TITLE",
    "public_base_url": "PUBLIC_BASE_URL",
    "opac_url": "SITE_OPAC_URL",
    "recommend_url": "SITE_RECOMMEND_URL",
    "contact_email": "NOTIFY_EMAIL",
    "contact_cc": "NOTIFY_CC",
    "mail_from": "SITE_MAIL_FROM",
    "logo_url": "SITE_LOGO_URL",
    "ils_mode": "SITE_ILS_MODE",
    "mail_mode": "SITE_MAIL_MODE",
    "enabled_languages": "SITE_ENABLED_LANGUAGES",
    "enable_lecturer_code": "SITE_ENABLE_LECTURER_CODE",
    "enable_credits": "SITE_ENABLE_CREDITS",
    "allow_public_download": "SITE_ALLOW_PUBLIC_DOWNLOAD",
}

_CACHE = {"ts": 0.0, "db": "", "data": None}


def invalidate_site_cache():
    _CACHE["ts"] = 0.0
    _CACHE["data"] = None


def get_site_config(db_path=None) -> dict:
    db_file = Path(db_path or os.getenv("SYLLABUS_DB_PATH") or DEFAULT_DB)
    now = time.monotonic()
    if _CACHE["data"] is not None and _CACHE["db"] == str(db_file) and (now - _CACHE["ts"]) < 5.0:
        return dict(_CACHE["data"])

    cfg = dict(DEFAULTS)
    for k, env_name in ENV_MAP.items():
        val = (os.getenv(env_name) or "").strip()
        if val:
            cfg[k] = val

    if db_file.exists():
        try:
            conn = sqlite3.connect(str(db_file), timeout=15)
            rows = conn.execute("SELECT key, value FROM settings WHERE key LIKE 'site.%'").fetchall()
            conn.close()
            for full_k, v in rows:
                short_k = full_k[5:]
                if short_k in cfg and v is not None:
                    val = v.strip()
                    if short_k in BOOL_KEYS:
                        cfg[short_k] = "1" if val in ("1", "true", "True", "on", "yes") else "0"
                    elif val or short_k in ("copyright_notice", "logo_url", "contact_cc", "recommend_url", "opac_url", "public_base_url"):
                        cfg[short_k] = val
        except Exception:
            pass

    cfg["opac_url"] = cfg["opac_url"].rstrip("/")
    cfg["public_base_url"] = cfg["public_base_url"].rstrip("/")
    cfg["recommend_url"] = cfg["recommend_url"].rstrip("/")
    langs = [x.strip() for x in cfg["enabled_languages"].split(",") if x.strip()]
    cfg["enabled_languages_list"] = langs or ["en"]
    sems = [x.strip() for x in cfg["custom_semesters"].split(",") if x.strip()]
    cfg["custom_semesters_list"] = sems or ["1st Semester", "2nd Semester", "Year End Break"]
    _CACHE.update({"ts": now, "db": str(db_file), "data": dict(cfg)})
    return cfg


def save_site_config(db_path, updates: dict):
    db_file = Path(db_path or DEFAULT_DB)
    conn = sqlite3.connect(str(db_file), timeout=30)
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '')")
        for k in DEFAULTS:
            if k in updates:
                val = (updates[k] or "").strip()
                if k in BOOL_KEYS:
                    val = "1" if val in ("1", "true", "True", "on", "yes") else "0"
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (f"site.{k}", val),
                )
        conn.commit()
    finally:
        conn.close()
    invalidate_site_cache()


def seed_stm_defaults_if_detected(db_path):
    """Preserve existing STM production values when migrating an existing STM installation."""
    db_file = Path(db_path or DEFAULT_DB)
    if not db_file.exists():
        return
    pub = (os.getenv("PUBLIC_BASE_URL") or "").lower()
    if "stm.edu.my" not in pub:
        return
    stm_preset = {
        "institution_name": "Seminari Theoloji Malaysia",
        "library_name": "STM Library",
        "portal_title": "STM Course Outline & Reserve System",
        "public_base_url": "https://syllabus.stm.edu.my",
        "opac_url": "https://libopac.stm.edu.my",
        "recommend_url": "https://recommendation.stm.edu.my",
        "contact_email": "library@stm2.edu.my",
        "contact_cc": "lib_asst2@stm2.edu.my",
        "mail_from": "noreply@stm.edu.my",
        "ils_mode": "koha_opac",
        "mail_mode": "digest",
        "enabled_languages": "en,zh,ms",
        "enable_lecturer_code": "0",
        "enable_credits": "0",
        "allow_public_download": "0",
    }
    conn = sqlite3.connect(str(db_file), timeout=30)
    try:
        for k, v in stm_preset.items():
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (f"site.{k}",)).fetchone()
            cur_v = (row[0] if row else "").strip()
            if not cur_v or cur_v == DEFAULTS.get(k, ""):
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (f"site.{k}", v),
                )
        conn.commit()
    finally:
        conn.close()
    invalidate_site_cache()
