from db_migrate import run_migrations, get_schema_version
from site_config import get_site_config, save_site_config, seed_stm_defaults_if_detected
import json
import os
import re
import smtplib
import sqlite3
import threading
import uuid
from datetime import datetime
from email.message import EmailMessage
from functools import wraps
from pathlib import Path

from flask import (
    Flask,
    abort,
    flash,
    redirect,
    render_template_string,
    request,
    send_from_directory,
    session,
    url_for,
)


try:
    from opencc import OpenCC
    _cc_t2s = OpenCC('t2s')
    _cc_s2t = OpenCC('s2t')
except Exception:
    _cc_t2s = _cc_s2t = None

def expand_zh_variants(text):
    variants = [text]
    if _cc_t2s and _cc_s2t:
        s_txt = _cc_t2s.convert(text)
        t_txt = _cc_s2t.convert(text)
        for v in (s_txt, t_txt):
            if v and v not in variants:
                variants.append(v)
    return variants

from flask import jsonify
app = Flask(__name__)

@app.context_processor
def _inject_site_globals():
    return {"site": get_site_config(DB_PATH)}


@app.route("/health")
def health_check():
    try:
        ver = get_schema_version(DB_PATH)
        return {"ok": True, "schema_version": ver}, 200
    except Exception as exc:
        return {"ok": False, "error": str(exc)}, 500


@app.route("/setup", methods=["GET", "POST"])
def first_run_setup():
    from flask import render_template, request, redirect, url_for, flash
    from werkzeug.security import generate_password_hash
    conn = get_db()
    user_cnt = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if user_cnt > 0:
        conn.close()
        return redirect(url_for("index"))
    if request.method == "POST":
        uname = (request.form.get("username") or "library_admin").strip()
        pwd = (request.form.get("password") or "").strip()
        inst = (request.form.get("institution_name") or "").strip()
        lib = (request.form.get("library_name") or "").strip()
        opac = (request.form.get("opac_url") or "").strip()
        ils_mode = (request.form.get("ils_mode") or "koha_opac").strip()
        email = (request.form.get("contact_email") or "").strip()
        langs = request.form.getlist("enabled_languages")
        en_lect = "1" if request.form.get("enable_lecturer_code") else "0"
        if len(pwd) < 6:
            conn.close()
            flash("Password must be at least 6 characters.", "err")
            return render_template("setup.html", site=get_site_config(DB_PATH))
        conn.execute(
            "INSERT INTO users (username, department, user_role, password_hash) VALUES (?, 'library', 'superadmin', ?)",
            (uname, generate_password_hash(pwd)),
        )
        conn.commit()
        conn.close()
        save_site_config(DB_PATH, {
            "institution_name": inst or "Theological Seminary",
            "library_name": lib or "Seminary Library",
            "opac_url": opac,
            "ils_mode": ils_mode,
            "contact_email": email or "library@example.edu",
            "enabled_languages": ",".join(langs) if langs else "en",
            "enable_lecturer_code": en_lect,
        })
        flash("Initial setup complete! Please log in with your Superadmin account.", "ok")
        return redirect(url_for("login"))
    conn.close()
    return render_template("setup.html", site=get_site_config(DB_PATH))


@app.route("/manage/catalog-import", methods=["POST"])
def manage_catalog_import():
    from flask import request, redirect, url_for, flash, session
    if session.get("role") != "library" and session.get("user_role") != "superadmin":
        return redirect(url_for("manage"))
    act = (request.form.get("action") or "upload").strip()
    if act == "clear":
        conn = get_db()
        conn.execute("DELETE FROM local_catalog_items")
        conn.commit()
        conn.close()
        flash("Local offline catalog snapshot cleared.", "ok")
        return redirect(url_for("manage") + "#superadmin-console")
    f = request.files.get("catalog_csv")
    if not f or not f.filename:
        flash("Please choose a CSV or TSV catalog file first.", "err")
        return redirect(url_for("manage") + "#superadmin-console")
    replace = request.form.get("replace_mode") != "append"
    try:
        from ils_adapter import import_local_catalog_csv
        res = import_local_catalog_csv(DB_PATH, f.read(), replace_existing=replace)
        flash(f"Imported {res['imported']} catalog records (Total in local snapshot: {res['total']}).", "ok")
    except Exception as exc:
        flash(f"Catalog CSV import failed: {exc}", "err")
    return redirect(url_for("manage") + "#superadmin-console")


@app.route("/manage/site-settings", methods=["POST"])
def manage_site_settings():
    from flask import request, redirect, url_for, flash, session
    if session.get("role") != "library" and session.get("user_role") != "superadmin":
        return redirect(url_for("manage"))
    text_fields = [
        "institution_name", "library_name", "portal_title", "public_base_url",
        "opac_url", "recommend_url", "contact_email", "contact_cc", "mail_from",
        "logo_url", "copyright_notice", "ils_mode", "mail_mode", "custom_semesters"
    ]
    updates = {k: (request.form.get(k) or "").strip() for k in text_fields}
    langs = [x.strip() for x in request.form.getlist("enabled_languages") if x.strip()]
    updates["enabled_languages"] = ",".join(langs) if langs else "en"
    updates["enable_lecturer_code"] = "1" if request.form.get("enable_lecturer_code") else "0"
    updates["enable_credits"] = "1" if request.form.get("enable_credits") else "0"
    updates["allow_public_download"] = "1" if request.form.get("allow_public_download") else "0"
    save_site_config(DB_PATH, updates)
    flash("Institution settings & feature toggles saved.", "ok")
    return redirect(url_for("manage") + "#superadmin-console")

def _load_persistent_secret():
    _FLASK_SECRET_FILE = Path('/app/data/.flask_secret')
    env_sk = os.getenv('SECRET_KEY', '').strip()
    if env_sk:
        return env_sk
    try:
        _FLASK_SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
        if _FLASK_SECRET_FILE.exists():
            val = _FLASK_SECRET_FILE.read_text(encoding='utf-8').strip()
            if len(val) >= 16:
                return val
        val = os.urandom(24).hex()
        _FLASK_SECRET_FILE.write_text(val, encoding='utf-8')
        return val
    except Exception:
        return 'stm-syllabus-fallback-secret-2026'
app.secret_key = _load_persistent_secret()
app.config["MAX_CONTENT_LENGTH"] = 250 * 1024 * 1024  # 250 MB

DATA_DIR = Path("/app/data")
UPLOAD_DIR = Path("/app/uploads")
DATA_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "syllabus.db"
PENDING_NOTICES_PATH = DATA_DIR / "pending_notices.json"

DEPARTMENTS = [
    ("registry", "Academic Office", "REGISTRY_PASSWORD"),
    ("tee_en", "TEE — English", "TEE_EN_PASSWORD"),
    ("tee_zh", "TEE — Chinese", "TEE_ZH_PASSWORD"),
    ("tee_ms", "TEE — Bahasa Melayu", "TEE_MS_PASSWORD"),
    ("tee_ta", "TEE — Tamil", "TEE_TA_PASSWORD"),
    ("grad", "Postgraduate Office", "GRAD_PASSWORD"),
    ("library", "Library", "LIBRARY_PASSWORD"),
]
DEPT_LABELS = {
    "registry": "Academic Office",
    "tee_en": "TEE — English",
    "tee_zh": "TEE — Chinese",
    "tee_ms": "TEE — Bahasa Melayu",
    "tee_ta": "TEE — Tamil",
    "postgrad": "Postgraduate Office",
    "library": "Library",
}
UPLOAD_ROLES = {"registry", "tee_en", "tee_zh", "tee_ms", "tee_ta", "grad"}

def load_departments_from_db(db_path=None):
    target_db = db_path or DB_PATH
    try:
        conn = sqlite3.connect(str(target_db))
        conn.row_factory = sqlite3.Row
        # Idempotently ensure optional courses.credits column exists
        c_cols = {r[1] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
        if "credits" not in c_cols:
            conn.execute("ALTER TABLE courses ADD COLUMN credits TEXT NOT NULL DEFAULT ''")
            conn.commit()
        tbl = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='departments'").fetchone()
        if not tbl:
            conn.close()
            return []
        rows = conn.execute("SELECT code, label, sort_order, is_uploadable FROM departments ORDER BY sort_order ASC, rowid ASC").fetchall()
        if not rows:
            has_stm = "stm.edu.my" in os.environ.get("PUBLIC_BASE_URL", "").lower()
            if not has_stm:
                c_row = conn.execute("SELECT 1 FROM courses WHERE department IN ('tee_en','tee_zh','registry') LIMIT 1").fetchone()
                has_stm = bool(c_row)
            if has_stm:
                seeds = [
                    ("registry", "Academic Office", 10, 1),
                    ("tee_en", "TEE — English", 20, 1),
                    ("tee_zh", "TEE — Chinese", 30, 1),
                    ("tee_ms", "TEE — Bahasa Melayu", 40, 1),
                    ("tee_ta", "TEE — Tamil", 50, 1),
                    ("postgrad", "Postgraduate Office", 60, 1),
                    ("library", "Library", 70, 0),
                ]
            else:
                seeds = [
                    ("biblical", "Biblical Studies", 10, 1),
                    ("theology", "Systematic & Historical Theology", 20, 1),
                    ("pastoral", "Pastoral & Practical Ministry", 30, 1),
                    ("postgrad", "Postgraduate Studies", 40, 1),
                    ("library", "Library", 50, 0),
                ]
            conn.executemany(
                "INSERT OR IGNORE INTO departments (code, label, sort_order, is_uploadable) VALUES (?, ?, ?, ?)",
                seeds,
            )
            conn.commit()
            rows = conn.execute("SELECT code, label, sort_order, is_uploadable FROM departments ORDER BY sort_order ASC, rowid ASC").fetchall()
        conn.close()
        DEPT_LABELS.clear()
        for r in rows:
            DEPT_LABELS[r["code"]] = r["label"]
        if "library" not in DEPT_LABELS:
            DEPT_LABELS["library"] = "Library"
        new_up = {r["code"] for r in rows if r["is_uploadable"] and r["code"] != "library"}
        if "postgrad" in new_up:
            new_up.add("grad")
        UPLOAD_ROLES.clear()
        UPLOAD_ROLES.update(new_up)
        if "DEPARTMENTS" in globals() and isinstance(DEPARTMENTS, list):
            had_lib = any(x[0] == "library" for x in DEPARTMENTS)
            DEPARTMENTS[:] = [
                (r["code"], r["label"], str(r["sort_order"]))
                for r in rows
                if had_lib or r["code"] != "library"
            ]
        return [dict(r) for r in rows]
    except Exception:
        return []


COMMON_PROGRAMMES = ["DipCM", "BTh", "BD", "MDiv", "MTh", "MMin", "DMin", "MCS", "TEE"]

NOTIFY_EMAIL = os.environ.get("NOTIFY_EMAIL", get_site_config(DB_PATH)["contact_email"])
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
DIGEST_DELAY_SECONDS = int(os.environ.get("DIGEST_DELAY_SECONDS", "180"))
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "https://course outline.stm.edu.my").rstrip("/")

ALLOWED_EXTS = {".pdf", ".doc", ".docx", ".txt", ".zip", ".png", ".jpg", ".jpeg"}
PREP_STATUSES = [
    ("Pending", "待確認"),
    ("Checking", "核對館藏中"),
    ("Ordering", "採購／待訂購"),
    ("Ready", "用書已備齊"),
]

_notice_lock = threading.Lock()
_flush_timer = None


def get_role_password(role_code: str) -> str:
    default_pwd = os.environ.get("REGISTRY_PASSWORD", "STM_Lib@2026")
    for code, _, env_var in DEPARTMENTS:
        if code == role_code:
            return os.environ.get(env_var) or default_pwd
    return default_pwd


from auth_users import init_users_db, verify_login, list_users, upsert_user, delete_user, change_own_password
init_users_db(DB_PATH)

from programmes_store import init_programmes_db, list_programmes, list_programmes_grouped, list_programmes_with_category, PROGRAMME_CATEGORIES, add_programme, delete_programme
init_programmes_db(DB_PATH)

from categories_store import init_categories_db, list_categories, add_category, delete_category
init_categories_db(DB_PATH)

from lecturers_store import (
    init_lecturers_db, list_lecturers, add_lecturer, delete_lecturer,
    list_alias_groups, add_alias_group, delete_alias_group,
    expand_lecturer_aliases, canonical_lecturer_label,
)
init_lecturers_db(DB_PATH)

from admin_tools import merge_lecturers, rollover_courses

from audit_trash import init_phase2_db, log_audit, list_audits, list_trash, restore_course, purge_course
init_phase2_db(DB_PATH)


def _auto_sync_co_course(conn, cid, code, yr, sem, inst, fn, sfn, now_s):
    c, sm, ins = (code or "").strip().lower(), (sem or "").strip().lower(), (inst or "").strip().lower()
    if not (c and yr and sm and ins and (sfn or "").strip()):
        return
    rows = conn.execute("SELECT id, syllabus_stored_name FROM courses WHERE id!=? AND COALESCE(deleted_at,'')='' AND LOWER(TRIM(course_code))=? AND year=? AND LOWER(TRIM(semester))=? AND LOWER(TRIM(instructor))=?", (cid, c, yr, sm, ins)).fetchall()
    for r in rows:
        if not (r["syllabus_stored_name"] or "").strip():
            conn.execute("UPDATE courses SET syllabus_filename=?, syllabus_stored_name=?, updated_at=? WHERE id=?", (fn, sfn, now_s, r["id"]))

def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            department TEXT NOT NULL DEFAULT 'registry',
            programme TEXT NOT NULL DEFAULT '',
            course_type TEXT NOT NULL DEFAULT '',
            year INTEGER NOT NULL,
            semester TEXT NOT NULL,
            course_code TEXT NOT NULL DEFAULT '',
            course_title TEXT NOT NULL,
            instructor_code TEXT NOT NULL DEFAULT '',
            instructor TEXT NOT NULL DEFAULT '',
            textbook_notes TEXT DEFAULT '',
            syllabus_filename TEXT DEFAULT '',
            syllabus_stored_name TEXT DEFAULT '',
            prep_status TEXT DEFAULT 'Pending',
            library_note TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
    if "department" not in cols:
        conn.execute("ALTER TABLE courses ADD COLUMN department TEXT NOT NULL DEFAULT 'registry'")
    if "programme" not in cols:
        conn.execute("ALTER TABLE courses ADD COLUMN programme TEXT NOT NULL DEFAULT ''")
    if "course_type" not in cols:
        conn.execute("ALTER TABLE courses ADD COLUMN course_type TEXT NOT NULL DEFAULT ''")
    if "instructor_code" not in cols:
        conn.execute("ALTER TABLE courses ADD COLUMN instructor_code TEXT NOT NULL DEFAULT ''")
    conn.commit()
    conn.close()


init_db()
run_migrations(DB_PATH)
load_departments_from_db(DB_PATH)
seed_stm_defaults_if_detected(DB_PATH)
def _load_pending_items():
    if not PENDING_NOTICES_PATH.exists():
        return []
    try:
        data = json.loads(PENDING_NOTICES_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_pending_items(items):
    PENDING_NOTICES_PATH.write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _send_email_now(subject: str, body: str):
    if not (SMTP_HOST and SMTP_USER and SMTP_PASSWORD and NOTIFY_EMAIL):
        return
    recipients = [e.strip() for e in NOTIFY_EMAIL.split(",") if e.strip()]
    if not recipients:
        return
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = SMTP_USER
    msg["To"] = ", ".join(recipients)
    msg.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
        server.starttls()
        server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(msg)


def _flush_pending_notices():
    global _flush_timer
    import html
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    with _notice_lock:
        _flush_timer = None
        items = _load_pending_items()
        if not items:
            return
        _save_pending_items([])
    rmap = {
        "新增科目": "Added Course", "更新科目": "Updated Course",
        "上傳大綱檔案": "Uploaded Course Outline",
        "上傳／更新大綱檔案": "Uploaded / Updated Course Outline",
        "上傳／更新{{ tr.th_file }}": "Uploaded / Updated Course Outline",
        "修改書目備註": "Updated Course Notes", "填寫書目備註": "Added Course Notes",
    }
    def clean_r(raw):
        ps = [x.strip() for x in str(raw or "").replace("、", ",").split(",") if x.strip()]
        return ", ".join(dict.fromkeys(rmap.get(x, x.replace("{{ tr.th_file }}", "Course Outline")) for x in ps)) or "Course Update"
    base_url = (globals().get("PUBLIC_BASE_URL") or (get_site_config(DB_PATH).get("public_base_url") or "")).rstrip("/")
    conn = get_db()
    plain = ["Hello STM Library Team,", "", f"Here is the recent digest of course outline updates ({len(items)} item(s)):", ""]
    cards = []
    for idx, it in enumerate(items, 1):
        code, title = (it.get("course_code") or "").strip(), (it.get("course_title") or "").strip()
        ctype, dept = (it.get("course_type") or "").strip(), (it.get("dept_label") or it.get("department") or "").strip()
        prog, yr, sem = (it.get("programme") or "").strip() or "-", str(it.get("year") or "").strip(), (it.get("semester") or "").strip()
        inst, notes = (it.get("instructor") or "").strip() or "TBA", (it.get("textbook_notes") or "").strip() or "None"
        upd, upby, rsn = (it.get("updated_at") or "").strip(), (it.get("uploaded_by") or dept or "Unknown").strip(), clean_r(it.get("reasons"))
        fname, stored = (it.get("syllabus_filename") or "").strip(), (it.get("syllabus_stored_name") or "").strip()
        if not stored and title:
            row = conn.execute("SELECT syllabus_filename, syllabus_stored_name FROM courses WHERE course_title=? AND year=? AND semester=? ORDER BY id DESC LIMIT 1", (title, it.get("year"), sem)).fetchone()
            if row:
                fname, stored = fname or (row["syllabus_filename"] or ""), row["syllabus_stored_name"] or ""
        dl_url = f"{base_url}/files/{stored}" if stored else ""
        cdisp = f"{code} {title}".strip() + (f" ({ctype})" if ctype else "")
        plain += [f"{idx}. [{rsn}] {dept} | {prog} | {yr} / {sem}", f"   Course: {cdisp} (Lecturer: {inst})", f"   File: {fname or 'Not uploaded'}"]
        if dl_url: plain.append(f"   Download: {dl_url}")
        plain += [f"   Notes: {notes}", f"   Uploaded By: {upby}", f"   Updated At: {upd}", ""]
        E = html.escape
        if dl_url:
            fcell = f'<a href="{E(dl_url)}" style="display:inline-block;padding:5px 11px;background:#16a34a;color:#fff;text-decoration:none;border-radius:5px;font-weight:600;font-size:13px;">Download File</a> <span style="color:#374151;font-size:13px;margin-left:6px;">{E(fname)}</span>'
        else:
            fcell = '<span style="color:#b45309;font-weight:600;">Not uploaded</span>'
        cards.append(f"""<div style="border:1px solid #e5e7eb;border-radius:8px;margin-bottom:14px;overflow:hidden;background:#fff;">
  <div style="background:#f9fafb;padding:9px 14px;border-bottom:1px solid #e5e7eb;font-size:13px;color:#374151;">
    <span style="display:inline-block;background:#fee2e2;color:#991b1b;font-weight:700;padding:2px 8px;border-radius:4px;margin-right:6px;">#{idx} {E(rsn)}</span>
    <strong>{E(dept)}</strong> &middot; {E(yr)} / {E(sem)}
  </div>
  
<table style="width:100%;border-collapse:collapse;font-size:13.5px;color:#1f2937;">
    <tr><td style="padding:7px 14px;width:120px;color:#6b7280;border-bottom:1px solid #f3f4f6;">Course</td><td style="padding:7px 14px;font-weight:600;border-bottom:1px solid #f3f4f6;">{E(cdisp)}</td></tr>
    <tr><td style="padding:7px 14px;color:#6b7280;border-bottom:1px solid #f3f4f6;">Programme</td><td style="padding:7px 14px;border-bottom:1px solid #f3f4f6;">{E(prog)}</td></tr>
    <tr><td style="padding:7px 14px;color:#6b7280;border-bottom:1px solid #f3f4f6;">Lecturer</td><td style="padding:7px 14px;border-bottom:1px solid #f3f4f6;">{E(inst)}</td></tr>
    <tr><td style="padding:7px 14px;color:#6b7280;border-bottom:1px solid #f3f4f6;">Course Outline</td><td style="padding:7px 14px;border-bottom:1px solid #f3f4f6;">{fcell}</td></tr>
    <tr><td style="padding:7px 14px;color:#6b7280;border-bottom:1px solid #f3f4f6;">Notes</td><td style="padding:7px 14px;border-bottom:1px solid #f3f4f6;">{E(notes)}</td></tr>
    <tr><td style="padding:7px 14px;color:#6b7280;border-bottom:1px solid #f3f4f6;">Uploaded By</td><td style="padding:7px 14px;font-weight:600;color:#1d4ed8;border-bottom:1px solid #f3f4f6;">{E(upby)}</td></tr>
    <tr><td style="padding:7px 14px;color:#6b7280;">Updated At</td><td style="padding:7px 14px;color:#6b7280;font-size:12.5px;">{E(upd)}</td></tr>
  </table></div>""")
    conn.close()
    plain += [f"System Portal: {base_url}", "", "Best regards,", "STM Course Outline System"]
    html_body = f"""<!DOCTYPE html><html><body style="margin:0;padding:20px;background:#f3f4f6;font-family:Arial,sans-serif;">
  <div style="max-width:640px;margin:0 auto;background:#fff;border-radius:10px;overflow:hidden;border:1px solid #e5e7eb;">
    <div style="background:#7f1d1d;color:#fff;padding:16px 20px;">
      <div style="font-size:17px;font-weight:700;">STM Course Outline Updates Digest</div>
      <div style="font-size:13px;opacity:0.9;margin-top:3px;">{len(items)} update(s) recorded in the portal</div>
    </div>
    <div style="padding:18px 20px;"><p style="margin:0 0 14px;font-size:14px;color:#374151;">Hello STM Library Team,</p>{''.join(cards)}
      <div style="margin-top:16px;padding-top:14px;border-top:1px solid #e5e7eb;text-align:center;">
        <a href="{base_url}" style="display:inline-block;padding:9px 18px;background:#7f1d1d;color:#fff;text-decoration:none;border-radius:6px;font-weight:600;font-size:13.5px;">Open Course Outline Portal</a>
      </div></div></div></body></html>"""
    smtp_pass = globals().get("SMTP_PASS") or globals().get("SMTP_PASSWORD")
    if not (SMTP_HOST and SMTP_USER and smtp_pass and NOTIFY_EMAIL): return
    from email.mime.application import MIMEApplication
    to_list = [x.strip() for x in re.split(r"[;,]+", str(NOTIFY_EMAIL or "")) if x.strip()]
    cc_list = [x.strip() for x in re.split(r"[;,]+", str(os.environ.get("NOTIFY_CC", "") or "")) if x.strip()]
    if not to_list: return
    msg = MIMEMultipart("mixed")
    alt = MIMEMultipart("alternative")
    msg["Subject"] = f"[STM Library] Course Outline Updates Digest ({len(items)} item(s))"
    msg["From"] = globals().get("SMTP_FROM") or SMTP_USER
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    alt.attach(MIMEText(chr(10).join(plain), "plain", "utf-8"))
    alt.attach(MIMEText(html_body, "html", "utf-8"))
    msg.attach(alt)
    for _it in items:
        _sn = str(_it.get("stored_name") or _it.get("syllabus_stored_name") or "").strip()
        if _sn and (UPLOAD_DIR / _sn).exists():
            _cb = _build_auto_bib_csv_bytes(_sn, _it)
            _part = MIMEApplication(_cb, _subtype="csv")
            _part.add_header("Content-Disposition", "attachment", filename=f"{Path(_sn).stem}_bib_opac.csv")
            msg.attach(_part)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=25) as srv:
        srv.starttls()
        srv.login(SMTP_USER, smtp_pass)
        srv.send_message(msg, from_addr=msg["From"], to_addrs=to_list + cc_list)


def _schedule_flush_locked():
    global _flush_timer
    if _flush_timer is not None:
        _flush_timer.cancel()
    _flush_timer = threading.Timer(DIGEST_DELAY_SECONDS, _flush_pending_notices)
    _flush_timer.daemon = True
    _flush_timer.start()



AUTO_BIB_DIR = DATA_DIR / "auto_bib"
AUTO_BIB_DIR.mkdir(parents=True, exist_ok=True)
_auto_bib_lock = threading.Lock()


def _auto_bib_cache_path(stored_name: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(stored_name or "").strip())
    return AUTO_BIB_DIR / f"{safe}.json"


def _run_auto_bib_and_match(stored_name: str) -> dict:
    sname = str(stored_name or "").strip()
    if not sname:
        return {}
    cpath = _auto_bib_cache_path(sname)
    with _auto_bib_lock:
        if cpath.exists():
            try:
                cached = json.loads(cpath.read_text(encoding="utf-8"))
                if isinstance(cached, dict) and cached.get("items") is not None:
                    return cached
            except Exception:
                pass
    fp = UPLOAD_DIR / sname
    if not fp.exists():
        return {}
    try:
        import bib_extract
        raw = bib_extract.extract_course_bib(fp) or {}
        combined = []
        for cat, label in (("required", "Required"), ("assigned", "Assigned / Red-Spot"), ("recommended", "Recommended")):
            for it in (raw.get(cat) or []):
                if isinstance(it, dict) and str(it.get("title") or "").strip():
                    row = dict(it)
                    row["_category"] = label
                    combined.append(row)
        matched = bib_extract.match_koha_items(combined) if combined else []
        counts = {"matched": 0, "uncertain": 0, "not_found": 0}
        for m in matched:
            st = str(m.get("koha_status") or "not_found").strip().lower()
            if st == "matched":
                counts["matched"] += 1
            elif st == "uncertain":
                counts["uncertain"] += 1
            else:
                counts["not_found"] += 1
        payload = {
            "stored_name": sname,
            "total": len(matched),
            "counts": counts,
            "items": matched[:120],
        }
        try:
            cpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        return payload
    except Exception:
        return {}



import time as _autobib_time

AUTO_BIB_DELAY_SECONDS = int(os.environ.get("AUTO_BIB_DELAY_SECONDS", "600") or 600)
AUTO_BIB_QUEUE_PATH = Path("/app/data/auto_bib_queue.json")
AUTO_BIB_QUEUE_LOCK_PATH = Path("/app/data/.auto_bib_queue.lock")
_auto_bib_timer_lock = threading.Lock()
_auto_bib_timer = None


def _with_auto_bib_queue_flock(fn):
    import fcntl
    AUTO_BIB_QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(AUTO_BIB_QUEUE_LOCK_PATH, "w", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            return fn()
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def _read_auto_bib_queue_unlocked() -> dict:
    if not AUTO_BIB_QUEUE_PATH.exists():
        return {}
    try:
        data = json.loads(AUTO_BIB_QUEUE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_auto_bib_queue_unlocked(q: dict) -> None:
    tmp = AUTO_BIB_QUEUE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(q, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, AUTO_BIB_QUEUE_PATH)


def _arm_auto_bib_timer(delay_sec: float) -> None:
    global _auto_bib_timer
    wait_s = max(1.0, float(delay_sec))
    with _auto_bib_timer_lock:
        if _auto_bib_timer is not None and _auto_bib_timer.is_alive():
            return
        t = threading.Timer(wait_s, _drain_auto_bib_queue)
        t.daemon = True
        _auto_bib_timer = t
        t.start()


def _schedule_auto_bib_delayed(stored_name: str, old_stored_name: str = "", delay_seconds: int | None = None) -> None:
    sname = Path(str(stored_name or "").strip()).name
    old_sname = Path(str(old_stored_name or "").strip()).name
    if not sname:
        return
    delay = AUTO_BIB_DELAY_SECONDS if delay_seconds is None else max(0, int(delay_seconds))
    run_at = _autobib_time.time() + delay

    def _enqueue():
        q = _read_auto_bib_queue_unlocked()
        if old_sname and old_sname != sname:
            q.pop(old_sname, None)
        q[sname] = run_at
        _write_auto_bib_queue_unlocked(q)

    try:
        _with_auto_bib_queue_flock(_enqueue)
        _arm_auto_bib_timer(delay)
    except Exception as exc:
        print(f"[AUTO-BIB QUEUE] schedule error for {sname}: {exc}", flush=True)


def _drain_auto_bib_queue() -> None:
    global _auto_bib_timer
    with _auto_bib_timer_lock:
        _auto_bib_timer = None

    while True:
        now_ts = _autobib_time.time()

        def _pop_due():
            q = _read_auto_bib_queue_unlocked()
            if not q:
                return None, None
            due = sorted((ts, sn) for sn, ts in q.items() if float(ts) <= now_ts)
            if due:
                _, target_sn = due[0]
                del q[target_sn]
                _write_auto_bib_queue_unlocked(q)
                return target_sn, None
            next_ts = min(float(ts) for ts in q.values())
            return None, max(1.0, next_ts - now_ts)

        try:
            target_sn, next_wait = _with_auto_bib_queue_flock(_pop_due)
        except Exception as exc:
            print(f"[AUTO-BIB QUEUE] pop error: {exc}", flush=True)
            return

        if not target_sn:
            if next_wait is not None:
                _arm_auto_bib_timer(next_wait)
            return

        try:
            cpath = _auto_bib_cache_path(target_sn)
            if cpath.exists():
                continue
            if not (UPLOAD_DIR / target_sn).is_file():
                continue
            conn = get_db()
            row = conn.execute(
                "SELECT id FROM courses WHERE COALESCE(deleted_at,'')='' AND syllabus_stored_name=? LIMIT 1",
                (target_sn,),
            ).fetchone()
            conn.close()
            if not row:
                continue
            print(f"[AUTO-BIB] Running delayed extraction & Koha match for {target_sn}", flush=True)
            _run_auto_bib_and_match(target_sn)
        except Exception as exc:
            print(f"[AUTO-BIB] failed for {target_sn}: {exc}", flush=True)


def _recover_auto_bib_queue() -> None:
    try:
        q = _with_auto_bib_queue_flock(_read_auto_bib_queue_unlocked)
        if not q:
            return
        now_ts = _autobib_time.time()
        next_ts = min(float(ts) for ts in q.values())
        jitter = 0.5 + (os.getpid() % 5) * 0.3
        _arm_auto_bib_timer(max(jitter, next_ts - now_ts + jitter))
    except Exception:
        pass


_recover_auto_bib_queue()

def _schedule_auto_bib_match(stored_name: str):
    sname = str(stored_name or "").strip()
    if not sname or not (UPLOAD_DIR / sname).exists():
        return
    threading.Thread(target=_run_auto_bib_and_match, args=(sname,), daemon=True).start()



def _auto_bib_sig(stored_name: str) -> str:
    import hashlib, hmac
    key = (str(app.secret_key or "") + str(SMTP_PASSWORD or "stm")).encode("utf-8")
    return hmac.new(key, str(stored_name or "").encode("utf-8"), hashlib.sha256).hexdigest()[:16]


def _is_purchase_needed(b: dict) -> bool:
    txt = f"{b.get('note') or ''} {b.get('title') or ''}".lower()
    return any(k in txt for k in ("purchase", "buy", "购买", "購買", "採購", "采购", "red-spot", "red spot", "红点", "紅點"))


def _sort_bib_items(items: list[dict]) -> list[dict]:
    def _key(b):
        cat = str(b.get("_category") or "").lower()
        is_red = 0 if ("assigned" in cat or "red" in cat) else (1 if "required" in cat else 2)
        is_buy = 0 if _is_purchase_needed(b) else 1
        return (is_red, is_buy)
    return sorted(items, key=_key)


def _build_auto_bib_csv_bytes(stored_name: str, meta: dict | None = None) -> bytes:
    import csv, io
    data = _run_auto_bib_and_match(stored_name) or {}
    items = _sort_bib_items(data.get("items") or [])
    m = meta or {}
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "No", "Course_Code", "Semester", "Lecturer", "Category", "Purchase_Needed",
        "Title", "Author", "Publisher", "Year", "ISBN", "Note",
        "OPAC_Status", "Call_Number", "Item_Status", "OPAC_URL"
    ])
    for idx, b in enumerate(items, 1):
        st = str(b.get("koha_status") or "not_found").strip().lower()
        st_lbl = "Matched" if st == "matched" else ("Check" if st == "uncertain" else "Not Found")
        writer.writerow([
            idx,
            m.get("course_code") or "",
            f"{m.get('year') or ''} {m.get('semester') or ''}".strip(),
            m.get("instructor") or "",
            b.get("_category") or "",
            "Yes" if _is_purchase_needed(b) else "",
            b.get("title") or "",
            b.get("author") or "",
            b.get("publisher") or "",
            b.get("year") or "",
            b.get("isbn") or "",
            b.get("note") or "",
            st_lbl,
            b.get("call_number") or "",
            b.get("item_status") or "",
            b.get("koha_url") or "",
        ])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


# [moved to routes_bib.py] api_auto_bib_csv


def _render_auto_bib_html(entry: dict) -> str:
    sname = str(entry.get("stored_name") or entry.get("syllabus_stored_name") or "").strip()
    if not sname:
        return ""
    data = _run_auto_bib_and_match(sname) or {}
    items = _sort_bib_items(data.get("items") or [])
    if not items:
        return (
            '<div style="margin-top:12px;padding:12px 14px;background:#fffbeb;border:1px solid #fde68a;border-radius:8px;font-size:13px;color:#92400e;">'
            '<strong>Auto Bib &amp; OPAC Match:</strong> No standard bibliography section detected in this file. Please review the original syllabus manually.'
            '</div>'
        )
    import html as _h
    cnt = data.get("counts") or {}
    m_n, u_n, nf_n = cnt.get("matched", 0), cnt.get("uncertain", 0), cnt.get("not_found", 0)
    sig = _auto_bib_sig(sname)
    csv_url = f"{PUBLIC_BASE_URL}/api/auto-bib-csv/{_h.escape(sname)}?sig={sig}"

    rows = []
    for idx, b in enumerate(items[:20], 1):
        bg = "#ffffff" if idx % 2 == 1 else "#f8fafc"
        title = _h.escape(str(b.get("title") or "").strip())
        author = _h.escape(str(b.get("author") or "").strip())
        year = _h.escape(str(b.get("year") or "").strip())
        cat = _h.escape(str(b.get("_category") or "").strip())
        st = str(b.get("koha_status") or "not_found").strip().lower()
        call_no = _h.escape(str(b.get("call_number") or "").strip())
        item_st = _h.escape(str(b.get("item_status") or "").strip())
        k_url = _h.escape(str(b.get("koha_url") or "").strip())

        tags = []
        if cat:
            c_bg, c_fg = ("#fee2e2", "#991b1b") if ("red" in cat.lower() or "assigned" in cat.lower()) else ("#e2e8f0", "#334155")
            tags.append(f'<span style="display:inline-block;background:{c_bg};color:{c_fg};padding:1px 6px;border-radius:4px;font-size:11px;font-weight:600;margin-right:4px;">{cat}</span>')
        if _is_purchase_needed(b):
            tags.append('<span style="display:inline-block;background:#fef2f2;color:#b91c1c;border:1px solid #fecaca;padding:1px 6px;border-radius:4px;font-size:11px;font-weight:600;">Purchase</span>')
        meta_txt = " · ".join(x for x in (author, year) if x)
        meta_line = f'<div style="margin-top:3px;font-size:12px;color:#64748b;">{"".join(tags)}{meta_txt}</div>'

        if st == "matched":
            st_badge = '<span style="display:inline-block;background:#dcfce7;color:#166534;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;">Matched</span>'
        elif st == "uncertain":
            st_badge = '<span style="display:inline-block;background:#fef3c7;color:#92400e;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;">Check</span>'
        else:
            st_badge = '<span style="display:inline-block;background:#fee2e2;color:#991b1b;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;">Not Found</span>'

        ddc_line = f'<div style="margin-top:4px;font-family:Consolas,monospace;font-size:12px;font-weight:700;color:#0f172a;">{call_no}</div>' if call_no else ''
        avail_line = f'<div style="margin-top:2px;font-size:11px;color:#475569;">{item_st}</div>' if item_st else ''
        opac_btn = f'<a href="{k_url}" style="display:inline-block;padding:4px 8px;background:#fff;border:1px solid #cbd5e1;border-radius:5px;color:#8b1e24;font-size:11px;font-weight:600;text-decoration:none;">OPAC</a>' if k_url else ''

        rows.append(
            f'<tr style="background:{bg};">'
            f'<td style="padding:8px 6px;border-top:1px solid #e2e8f0;color:#64748b;font-size:12px;vertical-align:top;text-align:center;width:26px;">{idx}</td>'
            f'<td style="padding:8px 8px;border-top:1px solid #e2e8f0;vertical-align:top;"><div style="font-size:13px;font-weight:600;color:#0f172a;line-height:1.35;">{title}</div>{meta_line}</td>'
            f'<td style="padding:8px 8px;border-top:1px solid #e2e8f0;vertical-align:top;width:165px;">{st_badge}{ddc_line}{avail_line}</td>'
            f'<td style="padding:8px 6px;border-top:1px solid #e2e8f0;vertical-align:top;text-align:right;width:54px;">{opac_btn}</td>'
            f'</tr>'
        )

    extra_note = f'<div style="padding:8px 12px;background:#f8fafc;border-top:1px solid #e2e8f0;color:#64748b;font-size:12px;">Showing first 20 of {len(items)} items. Open attached CSV for the full list.</div>' if len(items) > 20 else ''
    return (
        f'<div style="margin-top:14px;border:1px solid #e2e8f0;border-radius:8px;overflow:hidden;font-family:Arial,sans-serif;">'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;border-bottom:1px solid #e2e8f0;">'
        f'<tr><td style="padding:10px 12px;">'
        f'<div style="font-size:13px;font-weight:700;color:#8b1e24;margin-bottom:6px;">Auto Bib &amp; OPAC Match ({len(items)} items)</div>'
        f'<span style="display:inline-block;background:#dcfce7;color:#166534;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;margin-right:6px;">Matched: {m_n}</span>'
        f'<span style="display:inline-block;background:#fef3c7;color:#92400e;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;margin-right:6px;">Check: {u_n}</span>'
        f'<span style="display:inline-block;background:#fee2e2;color:#991b1b;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;">Not Found: {nf_n}</span>'
        f'</td><td style="padding:10px 12px;text-align:right;vertical-align:middle;">'
        f'<a href="{csv_url}" style="display:inline-block;background:#15803d;color:#fff;padding:6px 12px;border-radius:6px;text-decoration:none;font-size:12px;font-weight:700;">Download CSV</a>'
        f'</td></tr></table>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">'
        f'<thead><tr style="background:#f1f5f9;color:#475569;font-size:11px;text-transform:uppercase;letter-spacing:0.03em;">'
        f'<th style="padding:6px;text-align:center;">#</th>'
        f'<th style="padding:6px 8px;text-align:left;">Title &amp; Details</th>'
        f'<th style="padding:6px 8px;text-align:left;">OPAC / DDC / Status</th>'
        f'<th style="padding:6px;text-align:right;">Link</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table>{extra_note}</div>'
    )


def queue_library_notice(entry: dict):
    with _notice_lock:
        items = _load_pending_items()
        key = f"{entry.get('course_code')}|{entry.get('course_title')}|{entry.get('year')}|{entry.get('semester')}|{entry.get('programme')}"
        merged = []
        replaced = False
        for old in items:
            old_key = f"{old.get('course_code')}|{old.get('course_title')}|{old.get('year')}|{old.get('semester')}|{old.get('programme')}"
            if old_key == key:
                old_reasons = {r.strip() for r in str(old.get("reasons", "")).split("、") if r.strip()}
                new_reasons = {r.strip() for r in str(entry.get("reasons", "")).split("、") if r.strip()}
                combined = dict(entry)
                combined["reasons"] = "、".join(sorted(old_reasons | new_reasons))
                merged.append(combined)
                replaced = True
            else:
                merged.append(old)
        if not replaced:
            merged.append(entry)
        _save_pending_items(merged)
        _schedule_flush_locked()


if _load_pending_items():
    with _notice_lock:
        _schedule_flush_locked()



def course_lang_sort_key(row):
    title = (row["course_title"] if "course_title" in row.keys() else "") or ""
    code = ((row["course_code"] if "course_code" in row.keys() else "") or "").upper()
    dept = ((row["department"] if "department" in row.keys() else "") or "").lower()
    low_title = title.lower()

    # 3: 淡米爾文（Tamil Unicode 範圍或明確標示）
    if any("\u0b80" <= ch <= "\u0bff" for ch in title) or "tamil" in low_title or code.startswith("TAM"):
        return (3, code.lower(), low_title)

    # 2: 馬來文（僅比對明確的馬來文詞彙，避免誤傷英文課）
    bm_exact_phrases = (
        "bahasa melayu", "kepimpinan dan pelayanan", "pembacaan dan penulisan",
        "sejarah gereja", "perjanjian lama", "perjanjian baru",
        "melakukan teologi", "teologi kristian", "falsafah dan teologi",
        "kajian buku pb", "kajian buku pl"
    )
    if "tee_ms" in dept or any(phrase in low_title for phrase in bm_exact_phrases):
        return (2, code.lower(), low_title)

    # 1: 華文（含中文字或華文延伸部）
    if "tee_zh" in dept or any("\u4e00" <= ch <= "\u9fff" for ch in title):
        return (1, code.lower(), low_title)

    # 0: 英文（其餘課程皆視為英文課程排在最前）
    return (0, code.lower(), low_title)
def current_role():
    role = session.get("role")
    return role if role in DEPT_LABELS else None


def can_manage_course(course_row) -> bool:
    role = current_role()
    if not role:
        return False
    if role == "library":
        return True
    return course_row["department"] == role


def require_any_login(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_role():
            flash("請先選擇所屬部門或館員角色登入後再操作。", "error")
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


def require_library(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if current_role() != "library":
            flash("僅圖書館帳號可更新{{ tr.prep_status }}與館員備註。", "error")
            return redirect(url_for("manage"))
        return fn(*args, **kwargs)

    return wrapper


def save_syllabus_file(file_storage):
    if not file_storage or not file_storage.filename:
        return "", ""
    orig_name = file_storage.filename.strip()
    ext = Path(orig_name).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError(f"不支援的檔案格式（{ext}），請上傳 PDF、DOCX、DOC、TXT 或 ZIP。")
    safe_base = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(orig_name).stem).strip("_") or "course outline"
    stored_name = f"{uuid.uuid4().hex[:12]}_{safe_base}{ext}"
    file_storage.save(UPLOAD_DIR / stored_name)
    return orig_name, stored_name


def get_known_instructors(conn):
    rows = conn.execute(
        """
        SELECT DISTINCT TRIM(instructor_code) AS code, TRIM(instructor) AS name
        FROM courses
        WHERE TRIM(instructor_code) != '' OR TRIM(instructor) != ''
        ORDER BY code ASC, name ASC
        """
    ).fetchall()
    seen = {}
    for r in rows:
        c = (r["code"] or "").strip()
        n = (r["name"] or "").strip()
        key = (c.upper(), n)
        if key not in seen:
            seen[key] = {"code": c, "name": n}
    return list(seen.values())


from i18n_data import I18N, LANG_CHOICES, DEPT_LABELS_I18N

def current_lang() -> str:
    lang = (request.args.get("lang") or session.get("lang") or "en").strip().lower()
    return lang if lang in I18N else "en"

def get_status_map(lang: str) -> dict:
    tr = I18N.get(lang, I18N["en"])
    return {code: tr.get(f"status_{code}", fb) for code, fb in PREP_STATUSES}

@app.route("/lang/<lang_code>")
def set_language(lang_code):
    lang = (lang_code or "en").strip().lower()
    if lang in I18N:
        session["lang"] = lang
    ref = request.referrer
    return redirect(ref) if (ref and "/lang/" not in ref) else redirect(url_for("index"))


_TPL_DIR = Path(__file__).resolve().parent / "templates"
def _load_tpl(name: str) -> str:
    return (_TPL_DIR / name).read_text(encoding="utf-8")

BASE_HTML = _load_tpl("base.html")

INDEX_INNER = _load_tpl("index_inner.html")

LOGIN_INNER = _load_tpl("login_inner.html")

MANAGE_INNER = _load_tpl("manage_inner.html")


def render_page(title, inner_html, **ctx):
    role = current_role()
    lang = current_lang()
    tr = I18N[lang]
    if "status_map" not in ctx:
        ctx["status_map"] = get_status_map(lang)
    rendered_inner = render_template_string(
        inner_html, role=role, lang=lang, tr=tr,
        departments=DEPARTMENTS, dept_labels=DEPT_LABELS_I18N.get(lang, DEPT_LABELS),
        upload_roles=UPLOAD_ROLES, notify_email=NOTIFY_EMAIL,
        digest_delay=DIGEST_DELAY_SECONDS, **ctx,
    )
    return render_template_string(
        BASE_HTML, title=title, role=role, lang=lang,
        lang_choices=LANG_CHOICES, tr=tr, COMMON_PROGRAMMES=list_programmes(DB_PATH), dept_labels=DEPT_LABELS_I18N.get(lang, DEPT_LABELS),
        content=rendered_inner,
    )


DEPT_ORDER = ["registry", "tee_en", "tee_zh", "tee_ms", "tee_ta", "postgrad"]
def normalize_semester(raw_sem: str) -> str:
    s = (raw_sem or "").strip()
    low = s.lower()
    if any(k in low for k in ("sem 1", "semester 1", "1st sem", "first sem", "第一學期", "上學期", "1-5", "1–5")):
        return "Semester 1"
    if any(k in low for k in ("sem 2", "semester 2", "2nd sem", "second sem", "第二學期", "下學期", "5-10", "6-10", "5–10", "6–10")):
        return "Semester 2"
    if any(k in low for k in ("year end", "break", "sem 3", "semester 3", "3rd sem", "third sem", "第三學期", "10-12", "11-12", "10–12", "11–12")):
        return "Year End Break"
    m1 = ("jan", "feb", "mar", "apr", "may", "1月", "2月", "3月", "4月", "5月", "一月", "二月", "三月", "四月", "五月", "januari", "februari", "mac", "april", "mei")
    m2 = ("jun", "jul", "aug", "sep", "6月", "7月", "8月", "9月", "六月", "七月", "八月", "九月", "jun", "julai", "ogos", "september")
    m3 = ("oct", "nov", "dec", "10月", "11月", "12月", "十月", "十一月", "十二月", "oktober", "november", "disember")
    if any(k in low for k in m3):
        return "Year End Break"
    if any(k in low for k in m2):
        return "Semester 2"
    if any(k in low for k in m1):
        return "Semester 1"
    return s if s else "General"

def build_3tier_groups(rows):
    from collections import OrderedDict
    tree = OrderedDict()
    for d in DEPT_ORDER:
        tree[d] = OrderedDict()
    for r in rows:
        d = (r["department"] or "").strip()
        if d == "library":
            continue
        if d not in tree:
            tree[d] = OrderedDict()
        y = r["year"]
        sem = normalize_semester(r["semester"])
        tree[d].setdefault(y, OrderedDict()).setdefault(sem, []).append(r)
    for d, yrs in tree.items():
        for y in yrs:
            sems = yrs[y]
            ordered_sems = OrderedDict()
            for fixed in ("Semester 1", "Semester 2", "Year End Break"):
                if fixed in sems:
                    ordered_sems[fixed] = sems.pop(fixed)
            for k, v in sems.items():
                ordered_sems[k] = v
            yrs[y] = ordered_sems
    for d, yrs in tree.items():
        for y, sems in yrs.items():
            for sem, r_list in sems.items():
                r_list.sort(key=lambda r: (0 if (r["syllabus_stored_name"] or "").strip() else 1, course_lang_sort_key(r)))
    return OrderedDict((d, yrs) for d, yrs in tree.items() if yrs)


def _ensure_koha_col():
    c = get_db()
    try:
        c.execute("ALTER TABLE courses ADD COLUMN koha_url TEXT DEFAULT ''")
    except Exception:
        pass
    c.commit()
    c.close()

# [moved to routes_manage.py] manage_lib_feedback

_ensure_koha_col()
@app.route("/")

def index():
    q = (request.args.get("q") or "").strip()
    q_course = (request.args.get("q_course") or "").strip()
    q_lecturer = (request.args.get("q_lecturer") or "").strip()
    dept_filter = (request.args.get("dept") or "").strip()
    prog_filter = (request.args.get("programme") or "").strip()
    year_filter = (request.args.get("year") or "").strip()
    semester_filter = (request.args.get("semester") or "").strip()
    status_filter = (request.args.get("status") or "").strip()

    conn = get_db()
    all_years = [
        row["year"]
        for row in conn.execute("SELECT DISTINCT year FROM courses ORDER BY year DESC").fetchall()
    ]
    db_progs = [
        p.strip()
        for row in conn.execute("SELECT DISTINCT programme FROM courses WHERE TRIM(programme) != ''").fetchall()
        for p in row["programme"].replace("/", ",").split(",") if p.strip()
    ]
    all_programmes = list(dict.fromkeys(list_programmes(DB_PATH) + db_progs))

    sql = "SELECT * FROM courses WHERE COALESCE(deleted_at,'')=''"
    params = []
    if q:
        q_vars = expand_lecturer_aliases(DB_PATH, q, expand_zh_variants)
        or_blocks = []
        for qv in q_vars:
            like = f"%{qv}%"
            or_blocks.append("(course_code LIKE ? OR course_title LIKE ? OR course_type LIKE ? OR (0 AND ? IS NOT NULL) OR instructor LIKE ? OR textbook_notes LIKE ? OR library_note LIKE ? OR programme LIKE ?)")
            params.extend([like, like, like, like, like, like, like, like])
        sql += " AND (" + " OR ".join(or_blocks) + ")"
    if q_course:
        sql += " AND (course_code LIKE ? OR course_title LIKE ?)"
        params.extend([f"%{q_course}%", f"%{q_course}%"])
    if q_lecturer:
        l_vars = expand_lecturer_aliases(DB_PATH, q_lecturer, expand_zh_variants)
        l_blocks = []
        for lv in l_vars:
            like = f"%{lv}%"
            l_blocks.append("(instructor LIKE ? OR (0 AND ? IS NOT NULL))")
            params.extend([like, like])
        sql += " AND (" + " OR ".join(l_blocks) + ")"
    if dept_filter in DEPT_LABELS:
        sql += " AND department = ?"
        params.append(dept_filter)
    if prog_filter:
        sql += " AND programme LIKE ?"
        params.append(f"%{prog_filter}%")
    if year_filter.isdigit():
        sql += " AND year = ?"
        params.append(int(year_filter))
    if semester_filter:
        sf = semester_filter.strip().lower()
        if sf in ("semester 1", "1st semester", "sem 1", "1st"):
            sql += " AND (LOWER(semester) LIKE '%1st semester%' OR LOWER(semester) LIKE '%semester 1%')"
        elif sf in ("semester 2", "2nd semester", "sem 2", "2nd"):
            sql += " AND (LOWER(semester) LIKE '%2nd semester%' OR LOWER(semester) LIKE '%semester 2%')"
        else:
            sql += " AND LOWER(semester) LIKE ?"
            params.append(f"%{sf}%")
    if status_filter == "uploaded":
        sql += " AND TRIM(COALESCE(syllabus_stored_name, '')) != ''"
    elif status_filter == "missing":
        sql += " AND TRIM(COALESCE(syllabus_stored_name, '')) = ''"

    sql += " ORDER BY year DESC, semester ASC, programme ASC, course_code ASC, id DESC"
    rows = conn.execute(sql, params).fetchall()
    rows.sort(key=lambda r: 0 if (r["syllabus_stored_name"] or "").strip() else 1)
    shared_files = _get_shared_files(conn)
    conn.close()

    grouped = {}
    for r in rows:
        grouped.setdefault(r["year"], []).append(r)

    has_filter = bool(q or q_course or q_lecturer or dept_filter or prog_filter or year_filter or semester_filter or status_filter)
    return render_page(
        "課綱總覽",
        INDEX_INNER,
        q=q, q_course=q_course, q_lecturer=q_lecturer, shared_files=shared_files,
        dept_filter=dept_filter,
        prog_filter=prog_filter,
        year_filter=year_filter,
        semester_filter=semester_filter,
        status_filter=status_filter,
        all_years=all_years,
        all_programmes=all_programmes, COMMON_PROGRAMMES=list_programmes(DB_PATH), all_users=list_users(DB_PATH),
        prep_statuses=PREP_STATUSES,
        status_map=get_status_map(current_lang()),
        grouped_years=build_3tier_groups(rows),
        total_count=len(rows),
        has_filter=has_filter,
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        role = (request.form.get("role") or "").strip()
        pwd = request.form.get("password", "")
        u_obj = verify_login(DB_PATH, (request.form.get("username") or role).strip(), pwd)
        if u_obj:
            role = u_obj["department"]
            session["username"] = u_obj["username"]
            session["user_role"] = u_obj["user_role"]
            session["role"] = role
            flash(f"Logged in as: {DEPT_LABELS[role]}", "ok")
            nxt = request.args.get("next") or url_for("manage")
            return redirect(nxt)
        flash("部門或密碼錯誤，請重新確認。", "error")
    return render_page("管理登入", LOGIN_INNER)


@app.route("/logout")
def logout():
    session.pop("role", None)
    flash("已登出。", "ok")
    return redirect(url_for("index"))


# [moved to routes_manage.py] manage


# [moved to routes_manage.py] save_course


# [moved to routes_manage.py] toggle_bib_check

# [moved to routes_manage.py] update_prep


def _get_shared_files(conn):
    return {r[0] for r in conn.execute("SELECT syllabus_stored_name FROM courses WHERE COALESCE(deleted_at,'')='' AND TRIM(COALESCE(syllabus_stored_name,''))!='' GROUP BY syllabus_stored_name HAVING COUNT(*)>1").fetchall()}

def _safe_unlink(conn, stored_name):
    if not stored_name: return
    cnt = conn.execute("SELECT COUNT(*) FROM courses WHERE syllabus_stored_name=?", (stored_name,)).fetchone()[0]
    if cnt == 0:
        fp = UPLOAD_DIR / stored_name
        if fp.exists(): fp.unlink()

def _sem_months(s):
    low = (s or "").strip().lower()
    m_map = [
        (11, ("nov", "11月", "十一月")), (12, ("dec", "dis", "12月", "十二月")), (10, ("oct", "okt", "10月", "十月")),
        (1, ("jan", "1月", "一月")), (2, ("feb", "2月", "二月")), (3, ("mar", "mac", "3月", "三月")),
        (4, ("apr", "4月", "四月")), (5, ("may", "mei", "5月", "五月")), (6, ("jun", "6月", "六月")),
        (7, ("jul", "7月", "七月")), (8, ("aug", "ogo", "8月", "八月")), (9, ("sep", "9月", "九月")),
    ]
    found, tmp = [], low
    for num, keys in m_map:
        for k in keys:
            if k in tmp:
                found.append(num); tmp = tmp.replace(k, " "); break
    if found: return set(range(min(found), max(found) + 1))
    if any(k in low for k in ("1st sem", "sem 1", "semester 1", "first sem", "第一學期", "上學期")): return {1,2,3,4,5}
    if any(k in low for k in ("2nd sem", "sem 2", "semester 2", "second sem", "第二學期", "下學期")): return {6,7,8,9,10}
    if any(k in low for k in ("year end", "break", "3rd sem", "sem 3", "semester 3", "第三學期")): return {11,12}
    return set()
def _sem_match(s1, s2):
    a, b = (s1 or "").strip().lower(), (s2 or "").strip().lower()
    if not (a and b): return False
    if a == b: return True
    m1, m2 = _sem_months(a), _sem_months(b)
    return bool(m1 and m2 and (m1 & m2))

def _find_shared_syllabus(conn, code, yr, sem, inst):
    c, ins = (code or "").strip().lower(), (inst or "").strip().lower()
    if not (c and yr and sem and ins): return "", ""
    for r in conn.execute("SELECT semester, syllabus_filename, syllabus_stored_name FROM courses WHERE LOWER(TRIM(course_code))=? AND year=? AND LOWER(TRIM(instructor))=? AND TRIM(COALESCE(syllabus_stored_name,''))!='' ORDER BY id DESC", (c, yr, ins)):
        if _sem_match(sem, r["semester"]): return r["syllabus_filename"], r["syllabus_stored_name"]
    return "", ""

def _sync_shared_syllabus(conn, src_id, code, yr, sem, inst, orig, stored, old_stored, now_str):
    c, ins = (code or "").strip().lower(), (inst or "").strip().lower()
    if not (c and yr and sem and ins and stored): return []
    synced = []
    for r in conn.execute("SELECT id, department, semester, syllabus_stored_name FROM courses WHERE id!=? AND LOWER(TRIM(course_code))=? AND year=? AND LOWER(TRIM(instructor))=?", (src_id, c, yr, ins)):
        if not _sem_match(sem, r["semester"]): continue
        cur = (r["syllabus_stored_name"] or "").strip()
        if cur != stored:
            conn.execute("UPDATE courses SET syllabus_filename=?, syllabus_stored_name=?, updated_at=? WHERE id=?", (orig, stored, now_str, r["id"]))
            if cur: _safe_unlink(conn, cur)
            synced.append(DEPT_LABELS.get(r["department"], r["department"]))
    return list(dict.fromkeys(synced))


# [moved to routes_manage.py] delete_course



# [moved to routes_manage.py] delete_course_syllabus


@app.route("/preview-raw/<path:stored_name>")
def preview_raw_file(stored_name):
    if not current_role() and get_site_config(DB_PATH).get("allow_public_download") != "1":
        abort(403)
    safe_name = Path(stored_name).name
    fpath = UPLOAD_DIR / safe_name
    if not fpath.is_file():
        abort(404)
    return send_from_directory(UPLOAD_DIR, safe_name, as_attachment=False)

@app.route("/preview/<path:stored_name>")
def preview_file(stored_name):
    if not current_role() and get_site_config(DB_PATH).get("allow_public_download") != "1":
        return '<div style="padding:28px;text-align:center;color:#8B1E24;font-weight:600;">Please log in to preview course outlines.</div>', 403
    import html as _html
    safe_name = Path(stored_name).name
    fpath = UPLOAD_DIR / safe_name
    if not fpath.is_file():
        abort(404)
    conn = get_db()
    row = conn.execute("SELECT syllabus_filename FROM courses WHERE syllabus_stored_name = ?", (safe_name,)).fetchone()
    conn.close()
    dl_name = row["syllabus_filename"] if row and row["syllabus_filename"] else safe_name
    ext = Path(dl_name).suffix.lower()
    raw_url = url_for("preview_raw_file", stored_name=safe_name)
    dl_url = url_for("download_file", stored_name=safe_name)

    if ext == ".pdf":
        body_html = f'<iframe src="{raw_url}" style="width:100%;height:78vh;border:none;border-radius:6px;background:#525659;"></iframe>'
    elif ext == ".docx":
        try:
            import docx as _docx
            doc = _docx.Document(str(fpath))
            parts = []
            for block in doc.element.body:
                tag = block.tag.split("}")[-1]
                if tag == "p":
                    txt = "".join(block.itertext()).strip()
                    if not txt:
                        continue
                    style_el = block.find(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pStyle")
                    val = style_el.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val", "") if style_el is not None else ""
                    esc = _html.escape(txt)
                    if "Heading1" in val or "Title" in val:
                        parts.append(f"<h2 style='color:#8B1E24;margin:16px 0 8px;font-size:1.25rem;'>{esc}</h2>")
                    elif "Heading" in val:
                        parts.append(f"<h3 style='color:#1f2937;margin:12px 0 6px;font-size:1.08rem;'>{esc}</h3>")
                    else:
                        parts.append(f"<p style='margin:6px 0;line-height:1.65;'>{esc}</p>")
                elif tag == "tbl":
                    rows_html = []
                    for tr_el in block.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tr"):
                        tds = []
                        for tc_el in tr_el.findall("./{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tc"):
                            cell_txt = _html.escape(" ".join("".join(tc_el.itertext()).split()))
                            tds.append(f"<td style='border:1px solid #d1d5db;padding:6px 10px;vertical-align:top;'>{cell_txt}</td>")
                        if tds:
                            rows_html.append("<tr>" + "".join(tds) + "</tr>")
                    if rows_html:
                        parts.append("<div style='overflow-x:auto;margin:10px 0;'><table style='border-collapse:collapse;width:100%;font-size:0.92rem;'>" + "".join(rows_html) + "</table></div>")
            content = "".join(parts) if parts else "<p style='color:#6b7280;'>(Empty document)</p>"
            body_html = f'<div style="max-height:76vh;overflow-y:auto;padding:20px 24px;background:#fff;border:1px solid #e5e7eb;border-radius:6px;color:#111827;">{content}</div>'
        except Exception as ex:
            body_html = f'<div style="padding:24px;text-align:center;">Unable to render DOCX preview ({_html.escape(str(ex))}). <a class="btn btn-primary" href="{dl_url}">Download File</a></div>'
    elif ext == ".txt":
        txt = _html.escape(fpath.read_text(encoding="utf-8", errors="replace"))
        body_html = f'<pre style="max-height:76vh;overflow:auto;padding:18px;background:#f9fafb;border:1px solid #e5e7eb;border-radius:6px;white-space:pre-wrap;line-height:1.55;">{txt}</pre>'
    else:
        body_html = f'<div style="padding:36px 20px;text-align:center;"><p style="margin-bottom:14px;color:#374151;">Direct inline preview is supported for <b>.pdf</b>, <b>.docx</b>, and <b>.txt</b> files.<br>Legacy <b>.doc</b> or <b>.zip</b> files can be downloaded directly below:</p><a class="btn btn-primary" href="{dl_url}">Download {_html.escape(dl_name)}</a></div>'

    return f"""<div style="display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:12px;flex-wrap:wrap;">
      <div style="font-weight:700;color:#8B1E24;font-size:1.05rem;word-break:break-all;">{_html.escape(dl_name)}</div>
      <div style="display:flex;gap:8px;align-items:center;">
        <a class="btn btn-sm btn-primary" href="{dl_url}">Download</a>
        <button type="button" class="btn btn-sm" onclick="closePreviewModal()">✕ Close</button>
      </div>
    </div>{body_html}"""

# [moved to routes_manage.py] quick_upload_course

# [moved to routes_manage.py] export_missing_csv

# [moved to routes_bib.py] api_match_koha

_DOUBLE_DELETE_SCRIPT = _load_tpl("double_delete_script.html")

@app.after_request
def _inject_global_double_delete(response):
    try:
        ct = response.headers.get("Content-Type", "")
        if "text/html" in ct and not response.direct_passthrough:
            body = response.get_data(as_text=True)
            if "</body>" in body and 'id="ddModal"' not in body:
                body = body.replace("</body>", _DOUBLE_DELETE_SCRIPT + "\n</body>", 1)
                response.set_data(body)
    except Exception:
        pass
    return response

@app.errorhandler(Exception)
def _api_unhandled_exception(e):
    from werkzeug.exceptions import HTTPException
    if request.path.startswith('/api/'):
        code = e.code if isinstance(e, HTTPException) else 500
        return jsonify({'ok': False, 'error': f'{type(e).__name__}: {e}'}), code
    if isinstance(e, HTTPException):
        return e
    raise e



def _match_instructor_code(conn, inst_name: str, inst_code: str) -> tuple[str, str]:
    ""
    c_in = (inst_code or "").strip().upper()
    n_in = (inst_name or "").strip()
    known = get_known_instructors(conn)
    if c_in and not n_in:
        for k in known:
            if k["code"].upper() == c_in and k["name"]:
                return c_in, k["name"]
    if n_in and not c_in:
        low_n = n_in.lower()
        for k in known:
            kn = (k["name"] or "").strip().lower()
            if kn and (kn == low_n or (len(low_n) >= 5 and (low_n in kn or kn in low_n))):
                return k["code"], k["name"]
    return c_in, n_in


def _ingest_one_syllabus_file(
    orig_name: str,
    stored_name: str,
    default_dept: str,
    fallback_year: int,
    fallback_semester: str,
    prep_status: str,
    notify_mode: str,
    actor: str,
) -> dict:
    import bib_extract
    fp = UPLOAD_DIR / stored_name
    meta = bib_extract.extract_syllabus_metadata(fp, orig_name)

    year_val = meta.get("year") or fallback_year
    semester = meta.get("semester") or fallback_semester or (get_site_config(DB_PATH).get("custom_semesters_list") or ["1st Semester"])[0]
    chosen_dept = meta.get("department") or "registry"
    if default_dept and default_dept != "AUTO" and default_dept in DEPT_LABELS and default_dept != "library":
        chosen_dept = default_dept

    programme = (meta.get("programme") or "").strip()
    course_code = (meta.get("course_code") or "").strip().upper()
    course_title = (meta.get("course_title") or Path(orig_name).stem).strip()

    conn = get_db()
    inst_code, inst_name = _match_instructor_code(
        conn,
        meta.get("instructor") or "",
        meta.get("instructor_code") or "",
    )
    if get_site_config(DB_PATH).get("enable_lecturer_code") != "1":
        inst_code = ""
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    # 檢查是否已存在同年度、同學期、同課號/課名的課程（若存在則直接掛載課綱，避免重複）
    existing = None
    if course_code:
        cand = conn.execute(
            """
            SELECT * FROM courses
            WHERE COALESCE(deleted_at,'')=''
              AND department=? AND year=? AND LOWER(TRIM(course_code))=LOWER(TRIM(?))
            """,
            (chosen_dept, year_val, course_code),
        ).fetchall()
        for r in cand:
            if (r["semester"] or "").strip().lower() == semester.lower():
                existing = r
                break
    if not existing and course_title:
        cand = conn.execute(
            """
            SELECT * FROM courses
            WHERE COALESCE(deleted_at,'')=''
              AND department=? AND year=? AND LOWER(TRIM(course_title))=LOWER(TRIM(?))
            """,
            (chosen_dept, year_val, course_title),
        ).fetchall()
        for r in cand:
            if (r["semester"] or "").strip().lower() == semester.lower():
                existing = r
                break

    if existing:
        old_stored = (existing["syllabus_stored_name"] or "").strip()
        new_prog = (existing["programme"] or "").strip() or programme
        new_code = (existing["course_code"] or "").strip() or course_code
        new_inst_c = ""
        new_inst = (existing["instructor"] or "").strip() or inst_name
        conn.execute(
            """
            UPDATE courses
            SET programme=?, course_code=?, instructor_code=?, instructor=?,
                syllabus_filename=?, syllabus_stored_name=?, updated_at=?, updated_by=?
            WHERE id=?
            """,
            (new_prog, new_code, new_inst_c, new_inst, orig_name, stored_name, now_str, actor, existing["id"]),
        )
        if old_stored and old_stored != stored_name:
            try:
                old_fp = UPLOAD_DIR / Path(old_stored).name
                if old_fp.is_file():
                    old_fp.unlink()
            except Exception:
                pass
        action_type = "Updated"
        course_id = existing["id"]
    else:
        cur = conn.execute(
            """
            INSERT INTO courses (
                department, programme, course_type, year, semester,
                course_code, course_title, instructor_code, instructor,
                textbook_notes, syllabus_filename, syllabus_stored_name,
                prep_status, library_note, updated_at, updated_by
            ) VALUES (?, ?, '', ?, ?, ?, ?, ?, ?, '', ?, ?, ?, '', ?, ?)
            """,
            (
                chosen_dept,
                programme,
                year_val,
                semester,
                course_code,
                course_title,
                inst_code,
                inst_name,
                orig_name,
                stored_name,
                prep_status,
                now_str,
                actor,
            ),
        )
        action_type = "Inserted"
        course_id = cur.lastrowid

    conn.commit()
    conn.close()

    try:
        log_audit(
            DB_PATH,
            actor,
            current_role() or "library",
            "BATCH_IMPORT",
            f"{course_code} {course_title}".strip(),
            f"{action_type} | dept={chosen_dept}, year={year_val}, sem={semester}, notify={notify_mode}",
        )
    except Exception:
        pass

    # 僅在明確選擇 digest 模式時才加入電郵佇列；預設 silent 模式 0 封通知信
    if notify_mode == "digest":
        queue_library_notice(
            {
                "action": "批次新增" if action_type == "Inserted" else "批次更新大綱",
                "dept_label": DEPT_LABELS.get(chosen_dept, chosen_dept),
                "programme": programme,
                "year": year_val,
                "semester": semester,
                "course_code": course_code,
                "course_title": course_title,
                "instructor_code": "",
                "instructor": inst_name,
                "reasons": "批量匯入課綱",
                "syllabus_filename": orig_name,
                "textbook_notes": "",
                "updated_at": now_str,
            }
        )

    # 背景排隊自動讀取書目並比對 Koha 館藏
    if "_schedule_auto_bib_delayed" in globals():
        _schedule_auto_bib_delayed(stored_name, "", delay_seconds=2)
    else:
        t = threading.Thread(target=_run_auto_bib_and_match, args=(stored_name,), daemon=True)
        t.start()

    return {
        "ok": True,
        "course_id": course_id,
        "action": action_type,
        "filename": orig_name,
        "year": year_val,
        "semester": semester,
        "department": DEPT_LABELS.get(chosen_dept, chosen_dept),
        "programme": programme,
        "course_code": course_code,
        "course_title": course_title,
        "instructor": f"[{inst_code}] {inst_name}".strip() if inst_code else inst_name,
    }


# [moved to routes_manage.py] api_batch_upload_syllabus


# [moved to routes_manage.py] api_batch_upload_summary


# [moved to routes_bib.py] api_extract_bib

# [moved to routes_bib.py] api_batch_extract_bib

# [moved to routes_bib.py] api_send_selected_bib_email

@app.route("/files/<path:stored_name>")
def download_file(stored_name):
    if not current_role() and get_site_config(DB_PATH).get("allow_public_download") != "1":
        return redirect(url_for("login", next=request.path))
    safe_name = Path(stored_name).name
    fpath = UPLOAD_DIR / safe_name
    if not fpath.is_file():
        abort(404)
    conn = get_db()
    row = conn.execute(
        "SELECT syllabus_filename FROM courses WHERE syllabus_stored_name = ?",
        (safe_name,),
    ).fetchone()
    conn.close()
    dl_name = row["syllabus_filename"] if row and row["syllabus_filename"] else safe_name
    return send_from_directory(UPLOAD_DIR, safe_name, as_attachment=True, download_name=dl_name)



# [moved to routes_manage.py] bulk_import


# [moved to routes_manage.py] manage_users


# [moved to routes_manage.py] manage_change_password


# [moved to routes_manage.py] manage_programmes


@app.context_processor
def inject_programmes():
    return {
        "COMMON_PROGRAMMES": list_programmes(DB_PATH),
        "GROUPED_PROGRAMMES": list_programmes_grouped(DB_PATH),
        "PROGRAMMES_WITH_CAT": list_programmes_with_category(DB_PATH),
        "PROGRAMME_CATEGORIES": PROGRAMME_CATEGORIES,
    }


# [moved to routes_manage.py] manage_categories

@app.context_processor
def inject_categories():
    return {"COMMON_CATEGORIES": list_categories(DB_PATH)}


# [moved to routes_manage.py] manage_lecturers

@app.context_processor
def inject_lecturers():
    return {"COMMON_LECTURERS": list_lecturers(DB_PATH), "LECTURER_ALIAS_GROUPS": list_alias_groups(DB_PATH)}


@app.context_processor
def inject_users():
    ok = (session.get("role") == "library" or session.get("user_role") == "superadmin")
    return {"all_users": list_users(DB_PATH) if ok else []}


# [moved to routes_manage.py] manage_lecturers_merge

# [moved to routes_manage.py] manage_rollover


# [moved to routes_manage.py] manage_trash

@app.context_processor
def inject_phase2():
    ok = (session.get("role") == "library" or session.get("user_role") == "superadmin")
    return {"trash_courses": list_trash(DB_PATH) if ok else [], "audit_logs": list_audits(DB_PATH) if ok else []}

app.jinja_env.globals['set'] = set


import sys as _sys
from routes_bib import register_bib_routes as _register_bib_routes
_register_bib_routes(app, _sys.modules[__name__])
from routes_manage import register_manage_routes as _register_manage_routes
_register_manage_routes(app, _sys.modules[__name__])


# === STM_SMART_LISTS_ROUTE ===
@app.route("/api/manage/smart-lists", methods=["GET", "POST"])
def api_manage_smart_lists():
    import smart_lists as _sl_acl
    if not _sl_acl.can_access_smart_lists(session):
        return jsonify({'ok': False, 'error': 'Permission denied (Library / Academic Office only).'}), 403
    import smart_lists
    do_clean = (request.method == "POST")
    data = smart_lists.sanitize_and_build_lists(DB_PATH, apply_db_cleanup=do_clean)
    return jsonify({"ok": True, **data})


# STM_SMART_4LISTS_EDIT_ROUTE_START
@app.route("/api/manage/smart-lists/edit", methods=["POST"])
def api_manage_smart_lists_edit():
    import smart_lists as _sl_acl
    if not _sl_acl.can_access_smart_lists(session):
        return jsonify({'ok': False, 'error': 'Permission denied (Library / Academic Office only).'}), 403
    role = (session.get("role") or "").lower()
    if not session.get("user") and role not in ("superadmin", "library", "admin", "editor"):
        return jsonify({"ok": False, "error": "Unauthorized"}), 403
    data = request.get_json(silent=True) or {}
    import smart_lists as _sl
    res = _sl.edit_smart_list_item(
        DB_PATH,
        data.get("kind", ""),
        data.get("old_value", ""),
        data.get("new_value", ""),
    )
    status = 200 if res.get("ok") else 400
    return jsonify(res), status
# STM_SMART_4LISTS_EDIT_ROUTE_END



# STM_DEEP_CLEAN_ROUTE_START
@app.route("/api/manage/deep-clean", methods=["POST"])
def api_manage_deep_clean():
    role = (session.get("role") or "").lower()
    if not session.get("user") and role not in ("superadmin", "library", "admin"):
        return jsonify({"ok": False, "error": "Unauthorized"}), 403
    data = request.get_json(silent=True) or {}
    dry_run = bool(data.get("dry_run", False))
    import smart_lists as _sl
    res = _sl.deep_clean_and_distill_db(DB_PATH, dry_run=dry_run)
    status = 200 if res.get("ok") else 400
    return jsonify(res), status
# STM_DEEP_CLEAN_ROUTE_END



@app.context_processor
def _inject_stage3_departments():
    try:
        conn = get_db()
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT code, label, sort_order, is_uploadable FROM departments ORDER BY sort_order ASC, rowid ASC"
            ).fetchall()
        ]
        conn.close()
    except Exception:
        rows = [{"code": k, "label": v, "sort_order": 50, "is_uploadable": 0 if k == "library" else 1} for k, v in DEPT_LABELS.items()]
    return {"all_departments_rows": rows}


@app.route("/manage/departments", methods=["POST"])
def manage_departments():
    if session.get("role") != "library" and session.get("user_role") != "superadmin":
        return redirect(url_for("manage"))
    act = (request.form.get("action") or "add").strip()
    conn = get_db()
    if act == "add":
        import re as _re
        raw_code = (request.form.get("dept_code") or "").strip().lower()
        code = _re.sub(r"[^a-z0-9_]+", "_", raw_code).strip("_")
        label = (request.form.get("dept_label") or "").strip()
        try:
            sort_order = int(request.form.get("sort_order") or 50)
        except ValueError:
            sort_order = 50
        if not code or not label:
            conn.close()
            flash("Department code and display label are required.", "err")
            return redirect(url_for("manage"))
        conn.execute(
            "INSERT INTO departments (code, label, sort_order, is_uploadable) VALUES (?, ?, ?, 1) "
            "ON CONFLICT(code) DO UPDATE SET label=excluded.label, sort_order=excluded.sort_order",
            (code, label, sort_order),
        )
        conn.commit()
        conn.close()
        load_departments_from_db(DB_PATH)
        flash(f"Saved department: {label} ({code})", "ok")
        return redirect(url_for("manage"))
    elif act == "update":
        code = (request.form.get("dept_code") or "").strip()
        label = (request.form.get("dept_label") or "").strip()
        try:
            sort_order = int(request.form.get("sort_order") or 50)
        except ValueError:
            sort_order = 50
        if code and label:
            conn.execute("UPDATE departments SET label=?, sort_order=? WHERE code=?", (label, sort_order, code))
            conn.commit()
            load_departments_from_db(DB_PATH)
            flash(f"Updated department: {label}", "ok")
        conn.close()
        return redirect(url_for("manage"))
    elif act == "delete":
        code = (request.form.get("dept_code") or "").strip()
        if not code or code == "library":
            conn.close()
            flash("Cannot delete the Library system department.", "err")
            return redirect(url_for("manage"))
        c_cnt = conn.execute("SELECT COUNT(*) FROM courses WHERE department = ?", (code,)).fetchone()[0]
        u_cnt = conn.execute("SELECT COUNT(*) FROM users WHERE department = ?", (code,)).fetchone()[0]
        if c_cnt > 0 or u_cnt > 0:
            conn.close()
            flash(f"Cannot delete '{code}': {c_cnt} course(s) and {u_cnt} user(s) still assigned.", "err")
            return redirect(url_for("manage"))
        conn.execute("DELETE FROM departments WHERE code = ?", (code,))
        conn.commit()
        conn.close()
        load_departments_from_db(DB_PATH)
        flash(f"Deleted department '{code}'.", "ok")
        return redirect(url_for("manage"))
    conn.close()
    return redirect(url_for("manage"))


@app.after_request
def _persist_optional_course_credits(response):
    try:
        if request.method == "POST" and request.path == "/manage" and "credits" in request.form:
            credits_val = (request.form.get("credits") or "").strip()
            edit_id = (request.form.get("edit_id") or request.args.get("edit_id") or "").strip()
            code_val = (request.form.get("course_code") or "").strip().upper()
            title_val = (request.form.get("course_title") or "").strip()
            year_val = (request.form.get("year") or "").strip()
            sem_val = (request.form.get("semester") or "").strip()
            conn = get_db()
            if edit_id.isdigit():
                conn.execute("UPDATE courses SET credits=? WHERE id=?", (credits_val, int(edit_id)))
            elif title_val:
                row = conn.execute(
                    "SELECT id FROM courses WHERE course_title=? AND year=? AND semester=? AND course_code=? ORDER BY id DESC LIMIT 1",
                    (title_val, year_val, sem_val, code_val),
                ).fetchone()
                if row:
                    conn.execute("UPDATE courses SET credits=? WHERE id=?", (credits_val, row["id"]))
            conn.commit()
            conn.close()
    except Exception:
        pass
    return response


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)


# === STM_SECURITY_HEADERS_HARDENING ===
try:
    if "app" in globals():
        app.config.setdefault("SESSION_COOKIE_HTTPONLY", True)
        app.config.setdefault("SESSION_COOKIE_SAMESITE", "Lax")
        if getattr(app, "config", {}).get("PREFERRED_URL_SCHEME") == "https":
            app.config.setdefault("SESSION_COOKIE_SECURE", True)

        @app.after_request
        def _stm_set_security_headers(resp):
            resp.headers.setdefault("X-Content-Type-Options", "nosniff")
            resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
            resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            return resp
except Exception:
    pass
