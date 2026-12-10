import re
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def get_schema_version(db_path) -> int:
    conn = sqlite3.connect(str(db_path), timeout=30)
    try:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])
    finally:
        conn.close()


def run_migrations(db_path) -> int:
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_file), timeout=30, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        cur_ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if not MIGRATIONS_DIR.is_dir():
            return cur_ver

        files = []
        for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
            m = re.match(r"^(\d+)_.*\.sql$", f.name)
            if m:
                files.append((int(m.group(1)), f))

        for ver, sql_path in files:
            if ver <= cur_ver:
                continue
            sql_text = sql_path.read_text(encoding="utf-8")
            conn.execute("BEGIN IMMEDIATE")
            try:
                for stmt in sql_text.split(";"):
                    s = stmt.strip()
                    if s:
                        conn.execute(s)
                conn.execute(f"PRAGMA user_version = {ver}")
                conn.execute("COMMIT")
                cur_ver = ver
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return cur_ver
    finally:
        conn.close()
