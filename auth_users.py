import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash

DEFAULT_USERS = [
    ("library", "library", "superadmin", "stm_lib2026"),
    ("registry", "registry", "editor", "stm_ao2026"),
    ("tee_en", "tee_en", "editor", "stm_en2026"),
    ("tee_zh", "tee_zh", "editor", "stm_zh2026"),
    ("tee_ms", "tee_ms", "editor", "stm_ms2026"),
    ("tee_ta", "tee_ta", "editor", "stm_ta2026"),
    ("postgrad", "postgrad", "editor", "stm_pg2026"),
]

def init_users_db(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL, department TEXT NOT NULL, user_role TEXT NOT NULL DEFAULT 'editor', password_hash TEXT NOT NULL)")
    if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        for u, d, r, p in DEFAULT_USERS:
            conn.execute("INSERT INTO users (username, department, user_role, password_hash) VALUES (?, ?, ?, ?)", (u, d, r, generate_password_hash(p)))
    conn.commit()
    conn.close()

def verify_login(db_path, dept_or_user, pwd):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM users WHERE username = ? OR department = ?", (dept_or_user, dept_or_user)).fetchall()
    conn.close()
    for r in rows:
        if check_password_hash(r["password_hash"], pwd):
            return dict(r)
    return None

def list_users(db_path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT id, username, department, user_role FROM users ORDER BY user_role DESC, department, username").fetchall()
    conn.close()
    return [dict(r) for r in rows]

def upsert_user(db_path, username, department, pwd, user_role="editor"):
    if user_role not in ("superadmin", "admin", "editor", "viewer"): user_role = "editor"
    conn = sqlite3.connect(db_path)
    cur = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if cur:
        if pwd:
            conn.execute("UPDATE users SET department=?, user_role=?, password_hash=? WHERE id=?", (department, user_role, generate_password_hash(pwd), cur[0]))
        else:
            conn.execute("UPDATE users SET department=?, user_role=? WHERE id=?", (department, user_role, cur[0]))
    else:
        if not pwd: conn.close(); return False
        conn.execute("INSERT INTO users (username, department, user_role, password_hash) VALUES (?, ?, ?, ?)", (username, department, user_role, generate_password_hash(pwd)))
    conn.commit(); conn.close(); return True

def delete_user(db_path, uid):
    conn = sqlite3.connect(db_path)
    conn.execute("DELETE FROM users WHERE id = ? AND username != 'library'", (uid,))
    conn.commit()
    conn.close()

def change_own_password(db_path, username, old_pwd, new_pwd):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT id, password_hash FROM users WHERE username = ?", (username,)).fetchone()
    if not row or not check_password_hash(row["password_hash"], old_pwd):
        conn.close()
        return False
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new_pwd), row["id"]))
    conn.commit()
    conn.close()
    return True
