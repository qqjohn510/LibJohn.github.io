import re
import sqlite3

DEFAULT_PROGRAMMES = [
    "CertCM", "DipCM", "BCM", "BTh", "BD", "MDiv", "MTh", "MMin", "DMin", "MCS",
    "DipTh", "GradDipCS", "CertIS", "DipIS", "BIS", "GradDipCM", "MCM"
]

PROGRAMME_CATEGORIES = [
    "Certificate & Diploma",
    "Bachelor",
    "Master & Doctoral",
    "Other",
]

DEFAULT_CATEGORY_MAP = {
    "CertCM": "Certificate & Diploma",
    "DipCM": "Certificate & Diploma",
    "DipTh": "Certificate & Diploma",
    "CertIS": "Certificate & Diploma",
    "DipIS": "Certificate & Diploma",
    "GradDipCS": "Certificate & Diploma",
    "GradDipCM": "Certificate & Diploma",
    "BCM": "Bachelor",
    "BTh": "Bachelor",
    "BD": "Bachelor",
    "BIS": "Bachelor",
    "MDiv": "Master & Doctoral",
    "MTh": "Master & Doctoral",
    "MMin": "Master & Doctoral",
    "MCM": "Master & Doctoral",
    "MCS": "Master & Doctoral",
    "DMin": "Master & Doctoral",
    "PhD": "Master & Doctoral",
    "Ph.D": "Master & Doctoral",
    "ThM": "Master & Doctoral",
    "ThD": "Master & Doctoral",
    "DTh": "Master & Doctoral",
}

def infer_programme_category(name: str) -> str:
    n = (name or "").strip()
    if n in DEFAULT_CATEGORY_MAP:
        return DEFAULT_CATEGORY_MAP[n]
    low = n.lower()
    compact = low.replace(".", "")
    if compact in ("phd", "thd", "thm", "dth", "dmin", "mdiv", "mth", "mmin", "mcm", "mcs"):
        return "Master & Doctoral"
    if low.startswith(("cert", "dip", "graddip", "advdip")):
        return "Certificate & Diploma"
    if low.startswith("b") and len(n) <= 8:
        return "Bachelor"
    if low.startswith(("m", "d", "th.m", "ph.d")) and len(n) <= 8:
        return "Master & Doctoral"
    return "Other"

def init_programmes_db(db_path):
    c = sqlite3.connect(db_path)
    c.execute(
        "CREATE TABLE IF NOT EXISTS programmes ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "name TEXT UNIQUE NOT NULL, "
        "sort_order INTEGER NOT NULL DEFAULT 0, "
        "category TEXT NOT NULL DEFAULT '')"
    )
    cols = [r[1] for r in c.execute("PRAGMA table_info(programmes)").fetchall()]
    if "category" not in cols:
        c.execute("ALTER TABLE programmes ADD COLUMN category TEXT NOT NULL DEFAULT ''")
    if c.execute("SELECT COUNT(*) FROM programmes").fetchone()[0] == 0:
        for i, n in enumerate(DEFAULT_PROGRAMMES):
            c.execute(
                "INSERT OR IGNORE INTO programmes (name, sort_order, category) VALUES (?, ?, ?)",
                (n, i, infer_programme_category(n)),
            )
    rows = c.execute("SELECT id, name, category FROM programmes").fetchall()
    for rid, rname, rcat in rows:
        rcat_clean = (rcat or "").strip()
        if not rcat_clean:
            c.execute("UPDATE programmes SET category = ? WHERE id = ?", (infer_programme_category(rname), rid))
        elif (rname or "").strip().lower().replace(".", "") == "phd" and rcat_clean == "Other":
            c.execute("UPDATE programmes SET category = 'Master & Doctoral' WHERE id = ?", (rid,))
    c.commit()
    c.close()

def list_programmes(db_path):
    init_programmes_db(db_path)
    c = sqlite3.connect(db_path)
    rows = [r[0] for r in c.execute("SELECT name FROM programmes ORDER BY sort_order ASC, id ASC").fetchall()]
    c.close()
    return rows

def list_programmes_with_category(db_path):
    init_programmes_db(db_path)
    c = sqlite3.connect(db_path)
    rows = c.execute("SELECT name, category FROM programmes ORDER BY sort_order ASC, id ASC").fetchall()
    c.close()
    res = []
    for name, cat in rows:
        cat_clean = cat if cat in PROGRAMME_CATEGORIES else "Other"
        res.append({"name": name, "category": cat_clean})
    return res

def list_programmes_grouped(db_path):
    items = list_programmes_with_category(db_path)
    buckets = {cat: [] for cat in PROGRAMME_CATEGORIES}
    for it in items:
        buckets[it["category"]].append(it["name"])
    return [(cat, buckets[cat]) for cat in PROGRAMME_CATEGORIES]

def add_programme(db_path, name, category=None):
    init_programmes_db(db_path)
    n = (name or "").strip()
    if not n:
        return False
    cat = (category or "").strip()
    if cat not in PROGRAMME_CATEGORIES:
        cat = infer_programme_category(n)
    c = sqlite3.connect(db_path)
    existing = c.execute("SELECT 1 FROM programmes WHERE LOWER(name) = LOWER(?)", (n,)).fetchone()
    if existing:
        c.close()
        return False
    mx = c.execute("SELECT COALESCE(MAX(sort_order), -1) FROM programmes").fetchone()[0]
    cur = c.execute(
        "INSERT OR IGNORE INTO programmes (name, sort_order, category) VALUES (?, ?, ?)",
        (n, mx + 1, cat),
    )
    c.commit()
    c.close()
    return cur.rowcount > 0

def update_programme_category(db_path, name, category):
    init_programmes_db(db_path)
    n = (name or "").strip()
    cat = (category or "").strip()
    if not n or cat not in PROGRAMME_CATEGORIES:
        return False
    c = sqlite3.connect(db_path)
    cur = c.execute("UPDATE programmes SET category = ? WHERE name = ?", (cat, n))
    c.commit()
    c.close()
    return cur.rowcount > 0

def _cascade_programme_rename(conn, old_name: str, new_name: str):
    if not old_name or not new_name or old_name == new_name:
        return
    tables = [
        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        if r[0] and r[0] != "programmes" and not r[0].startswith("sqlite_")
    ]
    for tbl in tables:
        cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()]
        if "programme" not in cols:
            continue
        rows = conn.execute(
            f'SELECT rowid, programme FROM "{tbl}" WHERE programme LIKE ?',
            (f"%{old_name}%",),
        ).fetchall()
        for rid, prog_val in rows:
            if not prog_val:
                continue
            parts = [p.strip() for p in re.split(r"[,/]+", str(prog_val)) if p.strip()]
            changed = False
            new_parts = []
            for p in parts:
                rep = new_name if p == old_name else p
                if rep != p:
                    changed = True
                if rep not in new_parts:
                    new_parts.append(rep)
            if changed:
                conn.execute(
                    f'UPDATE "{tbl}" SET programme = ? WHERE rowid = ?',
                    (", ".join(new_parts), rid),
                )

def rename_programme(db_path, old_name, new_name, new_category=None):
    init_programmes_db(db_path)
    old_n = (old_name or "").strip()
    new_n = (new_name or "").strip()
    if not old_n or not new_n:
        return False, "Programme name cannot be empty."
    c = sqlite3.connect(db_path)
    src = c.execute("SELECT id, category FROM programmes WHERE name = ?", (old_n,)).fetchone()
    if not src:
        c.close()
        return False, f"Programme not found: {old_n}"
    cat = (new_category or "").strip()
    if cat not in PROGRAMME_CATEGORIES:
        cat = src[1] if src[1] in PROGRAMME_CATEGORIES else infer_programme_category(new_n)

    if old_n == new_n:
        c.execute("UPDATE programmes SET category = ? WHERE id = ?", (cat, src[0]))
        c.commit()
        c.close()
        return True, f"Updated {new_n}"

    dup = c.execute("SELECT id FROM programmes WHERE name = ? AND id != ?", (new_n, src[0])).fetchone()
    if dup:
        c.execute("DELETE FROM programmes WHERE id = ?", (src[0],))
        if new_category and new_category.strip() in PROGRAMME_CATEGORIES:
            c.execute("UPDATE programmes SET category = ? WHERE id = ?", (cat, dup[0]))
    else:
        c.execute("UPDATE programmes SET name = ?, category = ? WHERE id = ?", (new_n, cat, src[0]))

    _cascade_programme_rename(c, old_n, new_n)
    c.commit()
    c.close()
    return True, f"Renamed {old_n} → {new_n}"

def delete_programme(db_path, name):
    c = sqlite3.connect(db_path)
    cur = c.execute("DELETE FROM programmes WHERE name = ?", ((name or "").strip(),))
    c.commit()
    c.close()
    return cur.rowcount > 0
