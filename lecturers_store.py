import re, sqlite3, time

_ALIAS_CACHE = {"ts": 0.0, "db": "", "groups": []}


def _parse_aliases(raw: str) -> list[str]:
    parts = re.split(r'\s*(?:/|\||,|，|;|；|=)\s*', raw or "")
    out, seen = [], set()
    for p in parts:
        n = p.strip()
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return out


def init_lecturers_db(db_path):
    c = sqlite3.connect(db_path)
    c.execute("CREATE TABLE IF NOT EXISTS lecturers (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS lecturer_alias_groups (id INTEGER PRIMARY KEY AUTOINCREMENT, aliases TEXT NOT NULL)")
    if c.execute("SELECT COUNT(*) FROM lecturers").fetchone()[0] == 0:
        rows = c.execute("SELECT DISTINCT instructor FROM courses WHERE TRIM(COALESCE(instructor,'')) != ''").fetchall()
        names = set()
        for (raw,) in rows:
            for part in re.split(r'\s*(?:/|&|,)\s*', raw):
                n = part.strip()
                if n: names.add(n)
        for n in sorted(names, key=str.lower):
            c.execute("INSERT OR IGNORE INTO lecturers (name) VALUES (?)", (n,))
    c.commit(); c.close()


def list_lecturers(db_path):
    c = sqlite3.connect(db_path)
    rows = [r[0] for r in c.execute("SELECT name FROM lecturers ORDER BY LOWER(name) ASC").fetchall()]
    c.close(); return rows


def add_lecturer(db_path, name):
    n = (name or "").strip()
    if not n: return False
    c = sqlite3.connect(db_path)
    cur = c.execute("INSERT OR IGNORE INTO lecturers (name) VALUES (?)", (n,))
    c.commit(); c.close(); return cur.rowcount > 0


def delete_lecturer(db_path, name):
    c = sqlite3.connect(db_path)
    cur = c.execute("DELETE FROM lecturers WHERE name = ?", ((name or "").strip(),))
    c.commit(); c.close(); return cur.rowcount > 0


def _invalidate_alias_cache():
    _ALIAS_CACHE["ts"] = 0.0


def list_alias_groups(db_path, use_cache=False):
    now = time.monotonic()
    db_s = str(db_path)
    if use_cache and _ALIAS_CACHE["db"] == db_s and (now - _ALIAS_CACHE["ts"]) < 2.0:
        return _ALIAS_CACHE["groups"]
    c = sqlite3.connect(db_path)
    c.execute("CREATE TABLE IF NOT EXISTS lecturer_alias_groups (id INTEGER PRIMARY KEY AUTOINCREMENT, aliases TEXT NOT NULL)")
    rows = c.execute("SELECT id, aliases FROM lecturer_alias_groups ORDER BY id DESC").fetchall()
    c.close()
    groups = [{"id": r[0], "aliases": _parse_aliases(r[1]), "raw": r[1]} for r in rows if _parse_aliases(r[1])]
    _ALIAS_CACHE.update({"ts": now, "db": db_s, "groups": groups})
    return groups


def add_alias_group(db_path, raw_aliases: str):
    new_list = _parse_aliases(raw_aliases)
    if len(new_list) < 2:
        return False, "Please enter at least 2 names separated by / or comma."
    new_lowers = {x.lower() for x in new_list}
    c = sqlite3.connect(db_path)
    c.execute("CREATE TABLE IF NOT EXISTS lecturer_alias_groups (id INTEGER PRIMARY KEY AUTOINCREMENT, aliases TEXT NOT NULL)")
    existing = c.execute("SELECT id, aliases FROM lecturer_alias_groups ORDER BY id ASC").fetchall()
    matched_ids, merged = [], []
    for gid, raw in existing:
        als = _parse_aliases(raw)
        if any(a.lower() in new_lowers for a in als):
            matched_ids.append(gid)
            merged.extend(als)
    merged.extend(new_list)
    final_list = _parse_aliases(" / ".join(merged))
    final_str = " / ".join(final_list)
    if matched_ids:
        keep_id = matched_ids[0]
        c.execute("UPDATE lecturer_alias_groups SET aliases=? WHERE id=?", (final_str, keep_id))
        for drop_id in matched_ids[1:]:
            c.execute("DELETE FROM lecturer_alias_groups WHERE id=?", (drop_id,))
        msg = f"Updated alias group: {final_str}"
    else:
        c.execute("INSERT INTO lecturer_alias_groups (aliases) VALUES (?)", (final_str,))
        msg = f"Linked lecturer aliases: {final_str}"
    c.commit(); c.close()
    _invalidate_alias_cache()
    return True, msg


def delete_alias_group(db_path, group_id: int):
    c = sqlite3.connect(db_path)
    cur = c.execute("DELETE FROM lecturer_alias_groups WHERE id=?", (int(group_id),))
    c.commit(); c.close()
    _invalidate_alias_cache()
    return cur.rowcount > 0


def expand_lecturer_aliases(db_path, query: str, expand_zh_fn=None) -> list[str]:
    q = (query or "").strip()
    if not q:
        return []
    base_vars = list(expand_zh_fn(q)) if expand_zh_fn else [q]
    q_lowers = [v.lower() for v in base_vars]
    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in q)
    allow_sub = (has_cjk and len(q) >= 2) or (not has_cjk and len(q) >= 3)

    result = list(base_vars)
    seen = {v.lower() for v in result}

    for grp in list_alias_groups(db_path, use_cache=True):
        als = grp["aliases"]
        matched = False
        for a in als:
            a_vars = [v.lower() for v in (expand_zh_fn(a) if expand_zh_fn else [a])]
            for ql in q_lowers:
                for al in a_vars:
                    if ql == al or (allow_sub and (ql in al or al in ql)):
                        matched = True
                        break
                if matched:
                    break
            if matched:
                break
        if matched:
            for a in als:
                for av in (expand_zh_fn(a) if expand_zh_fn else [a]):
                    if av.lower() not in seen:
                        seen.add(av.lower())
                        result.append(av)
    return result


def canonical_lecturer_label(db_path, name: str, expand_zh_fn=None) -> str:
    n = (name or "").strip()
    if not n:
        return ""
    n_vars = {v.lower() for v in (expand_zh_fn(n) if expand_zh_fn else [n])}
    for grp in list_alias_groups(db_path, use_cache=True):
        for a in grp["aliases"]:
            a_vars = {v.lower() for v in (expand_zh_fn(a) if expand_zh_fn else [a])}
            if n_vars & a_vars:
                return " / ".join(grp["aliases"])
    return n
