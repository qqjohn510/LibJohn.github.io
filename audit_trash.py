import sqlite3
from datetime import datetime
from pathlib import Path

def init_phase2_db(db_path):
    c = sqlite3.connect(db_path)
    c.execute("CREATE TABLE IF NOT EXISTS audit_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, actor TEXT NOT NULL, role TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL, detail TEXT DEFAULT '')")
    for col in ("deleted_at TEXT DEFAULT ''", "deleted_by TEXT DEFAULT ''", "updated_by TEXT DEFAULT ''"):
        try: c.execute(f"ALTER TABLE courses ADD COLUMN {col}")
        except Exception: pass
    c.commit(); c.close()

def log_audit(db_path, actor, role, action, target, detail=""):
    c = sqlite3.connect(db_path)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("INSERT INTO audit_logs (created_at, actor, role, action, target, detail) VALUES (?,?,?,?,?,?)", (now, actor or "system", role or "", action, target, detail or ""))
    c.execute("DELETE FROM audit_logs WHERE id NOT IN (SELECT id FROM audit_logs ORDER BY id DESC LIMIT 500)")
    c.commit(); c.close()

def list_audits(db_path, limit=120):
    c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
    c.close(); return rows

def list_trash(db_path):
    c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute("SELECT * FROM courses WHERE COALESCE(deleted_at,'')!='' ORDER BY deleted_at DESC").fetchall()]
    c.close(); return rows

def restore_course(db_path, cid):
    c = sqlite3.connect(db_path); r = c.execute("SELECT course_code, course_title FROM courses WHERE id=?", (cid,)).fetchone()
    c.execute("UPDATE courses SET deleted_at='', deleted_by='' WHERE id=?", (cid,)); c.commit(); c.close()
    return f"{r[0]} {r[1]}".strip() if r else f"ID {cid}"

def purge_course(db_path, cid, upload_dir):
    c = sqlite3.connect(db_path); r = c.execute("SELECT course_code, course_title, syllabus_stored_name FROM courses WHERE id=?", (cid,)).fetchone()
    if r and r[2]:
        cnt = c.execute("SELECT COUNT(*) FROM courses WHERE syllabus_stored_name=? AND id!=?", (r[2], cid)).fetchone()[0]
        if cnt == 0:
            fp = Path(upload_dir) / r[2]
            if fp.exists(): fp.unlink()
    c.execute("DELETE FROM courses WHERE id=?", (cid,)); c.commit(); c.close()
    return f"{r[0]} {r[1]}".strip() if r else f"ID {cid}"
