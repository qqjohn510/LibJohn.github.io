import sqlite3
DEFAULT_CATEGORIES = ["Core", "Elective", "Guided Study"]
def init_categories_db(db_path):
    c = sqlite3.connect(db_path)
    c.execute("CREATE TABLE IF NOT EXISTS categories (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL, sort_order INTEGER NOT NULL DEFAULT 0)")
    if c.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
        for i, n in enumerate(DEFAULT_CATEGORIES):
            c.execute("INSERT OR IGNORE INTO categories (name, sort_order) VALUES (?, ?)", (n, i))
    c.commit(); c.close()
def list_categories(db_path):
    c = sqlite3.connect(db_path)
    rows = [r[0] for r in c.execute("SELECT name FROM categories ORDER BY sort_order ASC, id ASC").fetchall()]
    c.close(); return rows
def add_category(db_path, name):
    n = (name or "").strip()
    if not n: return False
    c = sqlite3.connect(db_path)
    mx = c.execute("SELECT COALESCE(MAX(sort_order), -1) FROM categories").fetchone()[0]
    cur = c.execute("INSERT OR IGNORE INTO categories (name, sort_order) VALUES (?, ?)", (n, mx + 1))
    c.commit(); c.close(); return cur.rowcount > 0
def delete_category(db_path, name):
    c = sqlite3.connect(db_path)
    cur = c.execute("DELETE FROM categories WHERE name = ?", ((name or "").strip(),))
    c.commit(); c.close(); return cur.rowcount > 0
