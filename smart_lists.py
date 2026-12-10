import re
from pathlib import Path
# STM_SQLITE_WAL_HELPER
def _stm_open_db(db_path: str, immediate: bool = False):
    import sqlite3 as _sq
    conn = _sq.connect(str(db_path), timeout=30.0, isolation_level=None)
    conn.row_factory = _sq.Row
    try:
        conn.execute("PRAGMA busy_timeout = 30000;")
        jm = conn.execute("PRAGMA journal_mode;").fetchone()
        cur_jm = (jm[0] if jm else "").lower()
        if cur_jm != "wal":
            conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
        if immediate:
            conn.execute("BEGIN IMMEDIATE;")
        return conn
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        raise

def norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _strip_outer_parens(s: str) -> str:
    while len(s) >= 4 and (
        (s.startswith("(") and s.endswith(")")) or (s.startswith("[") and s.endswith("]"))
    ):
        inner = s[1:-1].strip()
        if inner.count("(") == inner.count(")") and inner.count("[") == inner.count("]"):
            s = inner
        else:
            break
    return s


def clean_lecturer_name(raw: str):
    s = norm_space(raw)
    if not s:
        return "", ""
    extracted_code = ""
    m_code = PAREN_CODE_RE.search(s)
    if m_code:
        extracted_code = m_code.group(1).upper()
        s = norm_space(s[: m_code.start()])

    s = HONORIFIC_RE.sub("", s).strip()
    s = LEADING_CN_TITLE_RE.sub("", s).strip()
    s = TRAILING_CN_TITLE_RE.sub("", s).strip()
    s = norm_space(s.strip(".,;:-_/|()[]&"))

    low = s.lower()
    if not s or len(s) < 2 or low in NON_CATEGORY_EXACT:
        return "", ""
    if re.match(r"^(?:1st|2nd|3rd|4th)\s+sem", low) or "semester" in low or "year end" in low:
        return "", ""
    if re.fullmatch(r"\d{2,4}", s):
        return "", ""
    if COURSE_CODE_RE.match(s.replace(" ", "").upper()):
        return "", ""
    if LECT_CODE_RE.match(s) and len(s) <= 4:
        return "", s.upper()
    return s, extracted_code


def clean_lecturer_code(raw: str) -> str:
    s = re.sub(r"[^A-Za-z]", "", str(raw or "")).upper()
    if not LECT_CODE_RE.match(s):
        return ""
    if s.lower() in NON_CATEGORY_EXACT:
        return ""
    return s


def clean_course_code(raw: str) -> str:
    s = re.sub(r"[\s\-_]+", "", str(raw or "")).upper()
    if not COURSE_CODE_RE.match(s):
        return ""
    return s


def clean_course_title(raw: str, course_code: str = "", known_lecturers=None):
    s = norm_space(raw)
    if not s:
        return "", ""
    extracted_lect = ""

    if course_code:
        s = re.sub(r"^" + re.escape(course_code) + r"[\s:\-–—]+", "", s, flags=re.IGNORECASE).strip()
    s = re.sub(r"^[A-Z]{2,6}\d{2,4}[A-Z0-9]{0,3}[\s:\-–—]+", "", s).strip()

    for _ in range(6):
        prev = s
        s = _strip_outer_parens(s)
        s = LEADING_JUNK_PREFIX_RE.sub("", s).strip()
        s = LEADING_OUTLINE_RE.sub("", s).strip()
        s = LEADING_CN_OUTLINE_RE.sub("", s).strip()
        s = TRAILING_OUTLINE_RE.sub("", s).strip()
        s = TRAILING_CN_OUTLINE_RE.sub("", s).strip()
        s = TRAILING_SEMESTER_RE.sub("", s).strip()
        s = TRAILING_DATE_STAMP_RE.sub("", s).strip()
        s = TRAILING_MONTH_YEAR_RE.sub("", s).strip()

        if not re.search(r"(?:19|20)\d{2}\s*[-–—/~]\s*(?:19|20)\d{2}\s*$", s):
            s = re.sub(
                r"(?<!\bto\s)(?<!\bfrom\s)(?<!\bsince\s)(?<!\buntil\s)(?<!主后)(?<!主前)[\s\-–—_:|(/]+\b(?:19|20)\d{2}\)?\s*$",
                "",
                s,
                flags=re.IGNORECASE,
            ).strip()

        s = PAREN_CODE_RE.sub("", s).strip()

        m_hon = TRAILING_LECT_HONORIFIC_RE.search(s)
        if m_hon and m_hon.start() >= 3:
            cand_lect, _ = clean_lecturer_name(m_hon.group(0))
            if cand_lect and not extracted_lect:
                extracted_lect = cand_lect
            s = s[: m_hon.start()].strip(" -–—:|/,(").strip()

        if known_lecturers:
            low_s = s.lower()
            for kl in known_lecturers:
                kl_low = kl.lower()
                if len(kl_low) >= 4 and low_s.endswith(kl_low) and len(s) > len(kl) + 2:
                    prefix = s[: len(s) - len(kl)]
                    if re.search(r"[\s\-–—:|/,(]$", prefix):
                        if not extracted_lect:
                            extracted_lect = kl
                        s = prefix.rstrip(" -–—:|/,(").strip()
                        break

        s = _strip_outer_parens(s)
        if s == prev:
            break

    s = norm_space(s.strip(".,;:-_/|&"))
    low = s.lower()
    if len(s) < 2 or low in NON_CATEGORY_EXACT:
        return "", extracted_lect
    if "semester" in low or "year end break" in low:
        return "", extracted_lect
    if COURSE_CODE_RE.match(s.replace(" ", "").upper()):
        return "", extracted_lect
    if re.fullmatch(r"\d{2,4}", s):
        return "", extracted_lect
    if known_lecturers and any(low == kl.lower() for kl in known_lecturers):
        return "", s
    return s, extracted_lect


def canonical_title_key(title: str) -> str:
    k = re.sub(r"[^\w\u4e00-\u9fff]+", " ", str(title or "").lower()).strip()
    k = re.sub(r"\b(?:and|dan)\b", " ", k)
    k = re.sub(r"\s+", " ", k).strip()
    k = re.sub(r"^1\s+cor(?:inthians?)?$", "1 corinthian", k)
    k = re.sub(r"^2\s+cor(?:inthians?)?$", "2 corinthian", k)
    k = re.sub(r"^1\s+thess(?:alonians?)?$", "1 thessalonian", k)
    k = re.sub(r"^2\s+thess(?:alonians?)?$", "2 thessalonian", k)
    k = re.sub(r"^1\s+tim(?:othy)?$", "1 timothy", k)
    k = re.sub(r"^2\s+tim(?:othy)?$", "2 timothy", k)
    k = re.sub(r"^1\s+pet(?:er)?$", "1 peter", k)
    k = re.sub(r"^2\s+pet(?:er)?$", "2 peter", k)
    if len(k) >= 10 and k.endswith("s") and not k.endswith("ss"):
        k = k[:-1]
    return k


def _title_quality_score(t: str):
    has_lower = any("a" <= ch <= "z" for ch in t)
    is_shouty = t.isupper() and any("A" <= ch <= "Z" for ch in t)
    has_amp = "&" in t
    return (1 if (has_lower and not is_shouty) else 0, 0 if has_amp else 1, len(t))


def _pick_better_title(existing: str, candidate: str) -> str:
    if not existing:
        return candidate
    if not candidate:
        return existing
    if canonical_title_key(existing) == canonical_title_key(candidate):
        return candidate if _title_quality_score(candidate) > _title_quality_score(existing) else existing
    return existing


def _split_lecturers(raw: str):
    if not raw:
        return []
    parts = re.split(r"[,;/|&]+|\s+and\s+", str(raw), flags=re.IGNORECASE)
    out = []
    for p in parts:
        nm, cd = clean_lecturer_name(p)
        if nm:
            out.append((nm, cd))
    return out


def sanitize_and_build_lists(db_path: str, apply_db_cleanup: bool = True):
    stats = {"removed_non_category": 0, "merged_duplicates": 0, "cleaned_titles": 0}
    if not db_path or not os.path.exists(db_path):
        return {
            "course_codes": [],
            "course_titles": [],
            "lecturers": [],
            "lecturer_codes": [],
            "relations": [],
            "stats": stats,
        }

    conn = _stm_open_db(db_path, immediate=True)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    tables = {
        r["name"]
        for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }

    lect_table_names = []
    extracted_codes_by_lect = {}

    if "lecturers" in tables:
        cols = [r["name"] for r in cur.execute("PRAGMA table_info(lecturers)").fetchall()]
        name_col = "name" if "name" in cols else ("lecturer_name" if "lecturer_name" in cols else None)
        if name_col:
            has_rowid = True
            try:
                rows = cur.execute(f"SELECT rowid AS _rid, {name_col} AS nm FROM lecturers").fetchall()
            except sqlite3.OperationalError:
                has_rowid = False
                rows = cur.execute(f"SELECT {name_col} AS nm FROM lecturers").fetchall()

            seen_canon = {}
            to_delete_keys = []
            to_update = []
            for r in rows:
                key_val = r["_rid"] if has_rowid else (r["nm"] or "")
                raw_nm = r["nm"] or ""
                parts = _split_lecturers(raw_nm)
                if not parts:
                    to_delete_keys.append(key_val)
                    stats["removed_non_category"] += 1
                    continue
                if len(parts) > 1:
                    to_delete_keys.append(key_val)
                    stats["merged_duplicates"] += 1
                    for cn, ext_cd in parts:
                        lk = cn.lower()
                        if ext_cd:
                            extracted_codes_by_lect.setdefault(lk, set()).add(ext_cd)
                        if lk not in seen_canon:
                            seen_canon[lk] = cn
                            lect_table_names.append(cn)
                    continue

                cn, ext_cd = parts[0]
                lk = cn.lower()
                if ext_cd:
                    extracted_codes_by_lect.setdefault(lk, set()).add(ext_cd)
                if lk in seen_canon:
                    to_delete_keys.append(key_val)
                    stats["merged_duplicates"] += 1
                else:
                    seen_canon[lk] = cn
                    lect_table_names.append(cn)
                    if cn != raw_nm:
                        to_update.append((cn, key_val))

            if apply_db_cleanup and (to_delete_keys or to_update):
                where_col = "rowid" if has_rowid else name_col
                for kv in to_delete_keys:
                    cur.execute(f"DELETE FROM lecturers WHERE {where_col} = ?", (kv,))
                for cn, kv in to_update:
                    try:
                        cur.execute(f"UPDATE lecturers SET {name_col} = ? WHERE {where_col} = ?", (cn, kv))
                    except sqlite3.IntegrityError:
                        cur.execute(f"DELETE FROM lecturers WHERE {where_col} = ?", (kv,))
                for cn in lect_table_names:
                    try:
                        cur.execute(f"INSERT OR IGNORE INTO lecturers ({name_col}) VALUES (?)", (cn,))
                    except Exception:
                        pass
                conn.commit()

    for tbl in ("settings", "app_settings", "kv_store"):
        if tbl in tables:
            s_cols = [r["name"] for r in cur.execute(f"PRAGMA table_info({tbl})").fetchall()]
            if len(s_cols) >= 2:
                k_col, v_col = s_cols[0], s_cols[1]
                s_rows = cur.execute(f"SELECT {k_col} AS k, {v_col} AS v FROM {tbl}").fetchall()
                for sr in s_rows:
                    sk = str(sr["k"] or "")
                    if "lect" not in sk.lower():
                        continue
                    try:
                        arr = json.loads(sr["v"] or "[]")
                    except Exception:
                        continue
                    if isinstance(arr, list):
                        cleaned_arr = []
                        seen_s = set()
                        changed = False
                        for item in arr:
                            if not isinstance(item, str):
                                continue
                            parts = _split_lecturers(item)
                            if not parts:
                                stats["removed_non_category"] += 1
                                changed = True
                                continue
                            if len(parts) > 1:
                                changed = True
                            for cn, ext_cd in parts:
                                lk = cn.lower()
                                if ext_cd:
                                    extracted_codes_by_lect.setdefault(lk, set()).add(ext_cd)
                                if lk in seen_s:
                                    stats["merged_duplicates"] += 1
                                    changed = True
                                    continue
                                seen_s.add(lk)
                                cleaned_arr.append(cn)
                                lect_table_names.append(cn)
                                if cn != item:
                                    changed = True
                        if apply_db_cleanup and changed:
                            cur.execute(
                                f"UPDATE {tbl} SET {v_col} = ? WHERE {k_col} = ?",
                                (json.dumps(cleaned_arr, ensure_ascii=False), sr["k"]),
                            )
                            conn.commit()

    code_map = {}
    title_map = {}
    lect_map = {}
    lcode_map = {}
    relations = []
    rel_seen = set()

    for cn in lect_table_names:
        lk = cn.lower()
        entry = lect_map.setdefault(lk, {"name": cn, "codes": set(), "courses": {}, "count": 0})
        for cd in extracted_codes_by_lect.get(lk, ()):
            entry["codes"].add(cd)
            lcode_map.setdefault(
                cd, {"code": cd, "lecturers": set(), "courses": {}, "count": 0}
            )["lecturers"].add(cn)

    if "courses" in tables:
        c_cols = {r["name"] for r in cur.execute("PRAGMA table_info(courses)").fetchall()}
        where_clause = "WHERE COALESCE(deleted_at, '') = ''" if "deleted_at" in c_cols else ""
        order_clause = "ORDER BY COALESCE(year, 0) DESC, id DESC" if "year" in c_cols else "ORDER BY id DESC"
        select_cols = [
            c
            for c in (
                "id", "department", "year", "semester", "programme",
                "course_code", "course_title", "course_type", "category",
                "instructor", "instructor_code",
            )
            if c in c_cols
        ]
        c_rows = cur.execute(
            f"SELECT {', '.join(select_cols)} FROM courses {where_clause} {order_clause}"
        ).fetchall()

        known_lects_set = set(lect_table_names)
        for row in c_rows:
            for nm, _ in _split_lecturers(row["instructor"] if "instructor" in row.keys() else ""):
                known_lects_set.add(nm)
        known_lects_sorted = sorted(known_lects_set, key=len, reverse=True)

        # First pass: determine canonical best title per canonical_title_key
        best_title_by_canon = {}
        parsed_rows = []
        for row in c_rows:
            rd = dict(row)
            ccode = clean_course_code(rd.get("course_code", ""))
            raw_title = norm_space(rd.get("course_title", ""))
            ctitle, title_extracted_lect = clean_course_title(raw_title, ccode, known_lects_sorted)
            if ctitle:
                tk = canonical_title_key(ctitle)
                best_title_by_canon[tk] = _pick_better_title(best_title_by_canon.get(tk, ""), ctitle)
            parsed_rows.append((rd, ccode, raw_title, ctitle, title_extracted_lect))

        for rd, ccode, raw_title, ctitle, title_extracted_lect in parsed_rows:
            if ctitle:
                ctitle = best_title_by_canon.get(canonical_title_key(ctitle), ctitle)

            raw_inst = rd.get("instructor", "")
            raw_icode = rd.get("instructor_code", "")
            cat = norm_space(rd.get("course_type") or rd.get("category") or "")
            dept = norm_space(rd.get("department", ""))
            yr = norm_space(rd.get("year", ""))
            progs = [
                norm_space(p)
                for p in re.split(r"[,;/]+", str(rd.get("programme", "") or ""))
                if norm_space(p)
            ]

            parsed_lects = _split_lecturers(raw_inst)
            if title_extracted_lect and not any(
                nm.lower() == title_extracted_lect.lower() for nm, _ in parsed_lects
            ):
                parsed_lects.append((title_extracted_lect, ""))

            if apply_db_cleanup and "id" in rd and ctitle and ctitle != raw_title:
                try:
                    if not norm_space(raw_inst) and parsed_lects and "instructor" in c_cols:
                        cur.execute(
                            "UPDATE courses SET course_title = ?, instructor = ? WHERE id = ?",
                            (ctitle, ", ".join(nm for nm, _ in parsed_lects), rd["id"]),
                        )
                    else:
                        cur.execute(
                            "UPDATE courses SET course_title = ? WHERE id = ?",
                            (ctitle, rd["id"]),
                        )
                    stats["cleaned_titles"] += 1
                except Exception:
                    pass

            explicit_icode = clean_lecturer_code(raw_icode)
            if not explicit_icode and len(parsed_lects) == 1 and parsed_lects[0][1]:
                explicit_icode = parsed_lects[0][1]

            clean_lect_names = []
            for nm, embedded_cd in parsed_lects:
                lk = nm.lower()
                if lk not in lect_map:
                    lect_map[lk] = {"name": nm, "codes": set(), "courses": {}, "count": 0}
                lect_map[lk]["count"] += 1
                clean_lect_names.append(lect_map[lk]["name"])

                cd_for_lect = embedded_cd or (explicit_icode if len(parsed_lects) == 1 else "")
                if cd_for_lect:
                    lect_map[lk]["codes"].add(cd_for_lect)
                    lcode_map.setdefault(
                        cd_for_lect,
                        {"code": cd_for_lect, "lecturers": set(), "courses": {}, "count": 0},
                    )
                    lcode_map[cd_for_lect]["lecturers"].add(lect_map[lk]["name"])
                    lcode_map[cd_for_lect]["count"] += 1

                if ccode or ctitle:
                    ckey = f"{ccode}|{canonical_title_key(ctitle)}"
                    lect_map[lk]["courses"][ckey] = {
                        "course_code": ccode,
                        "course_title": ctitle,
                        "category": cat,
                        "department": dept,
                        "programmes": progs,
                    }
                    if cd_for_lect:
                        lcode_map[cd_for_lect]["courses"][ckey] = {
                            "course_code": ccode,
                            "course_title": ctitle,
                            "category": cat,
                            "department": dept,
                            "programmes": progs,
                        }

            if explicit_icode and explicit_icode not in lcode_map:
                lcode_map[explicit_icode] = {
                    "code": explicit_icode,
                    "lecturers": set(clean_lect_names),
                    "courses": {},
                    "count": 1,
                }

            if ccode:
                entry = code_map.setdefault(
                    ccode,
                    {
                        "code": ccode,
                        "titles": [],
                        "latest_lecturers": clean_lect_names[:],
                        "latest_lecturer_code": explicit_icode,
                        "lecturers": [],
                        "lecturer_codes": [],
                        "category": cat,
                        "department": dept,
                        "programmes": progs,
                        "count": 0,
                    },
                )
                entry["count"] += 1
                if ctitle:
                    ct_canon = canonical_title_key(ctitle)
                    existing_idx = next(
                        (i for i, t in enumerate(entry["titles"]) if canonical_title_key(t) == ct_canon),
                        None,
                    )
                    if existing_idx is None:
                        entry["titles"].append(ctitle)
                    else:
                        entry["titles"][existing_idx] = _pick_better_title(entry["titles"][existing_idx], ctitle)
                for nm in clean_lect_names:
                    if nm not in entry["lecturers"]:
                        entry["lecturers"].append(nm)
                if explicit_icode and explicit_icode not in entry["lecturer_codes"]:
                    entry["lecturer_codes"].append(explicit_icode)
                if not entry["category"] and cat:
                    entry["category"] = cat

            if ctitle:
                tk = canonical_title_key(ctitle)
                tentry = title_map.setdefault(
                    tk,
                    {
                        "title": ctitle,
                        "codes": [],
                        "latest_lecturers": clean_lect_names[:],
                        "latest_lecturer_code": explicit_icode,
                        "lecturers": [],
                        "lecturer_codes": [],
                        "category": cat,
                        "department": dept,
                        "programmes": progs,
                        "count": 0,
                    },
                )
                tentry["title"] = _pick_better_title(tentry["title"], ctitle)
                tentry["count"] += 1
                if ccode and ccode not in tentry["codes"]:
                    tentry["codes"].append(ccode)
                for nm in clean_lect_names:
                    if nm not in tentry["lecturers"]:
                        tentry["lecturers"].append(nm)
                if explicit_icode and explicit_icode not in tentry["lecturer_codes"]:
                    tentry["lecturer_codes"].append(explicit_icode)
                if not tentry["category"] and cat:
                    tentry["category"] = cat

            if ccode or ctitle or clean_lect_names or explicit_icode:
                rsig = (
                    ccode,
                    canonical_title_key(ctitle),
                    ",".join(n.lower() for n in clean_lect_names),
                    explicit_icode,
                )
                if rsig not in rel_seen:
                    rel_seen.add(rsig)
                    relations.append(
                        {
                            "course_code": ccode,
                            "course_title": ctitle,
                            "instructor": ", ".join(clean_lect_names),
                            "instructor_code": explicit_icode,
                            "category": cat,
                            "department": dept,
                            "programmes": progs,
                            "year": yr,
                        }
                    )

        if apply_db_cleanup and stats["cleaned_titles"] > 0:
            conn.commit()

    conn.close()

    return {
        "course_codes": sorted(code_map.values(), key=lambda x: (-x["count"], x["code"])),
        "course_titles": sorted(title_map.values(), key=lambda x: (-x["count"], x["title"].lower())),
        "lecturers": sorted(
            [
                {
                    "name": v["name"],
                    "codes": sorted(v["codes"]),
                    "courses": list(v["courses"].values()),
                    "count": v["count"],
                }
                for v in lect_map.values()
            ],
            key=lambda x: x["name"].lower(),
        ),
        "lecturer_codes": sorted(
            [
                {
                    "code": v["code"],
                    "lecturers": sorted(v["lecturers"]),
                    "courses": list(v["courses"].values()),
                    "count": v["count"],
                }
                for v in lcode_map.values()
            ],
            key=lambda x: x["code"],
        ),
        "relations": relations,
        "stats": stats,
    }

# STM_SMART_4LISTS_EDIT_FN_START
def edit_smart_list_item(db_path: str, kind: str, old_value: str, new_value: str):
    """Renames, merges, or deletes an item across lecturers and courses tables."""
    kind = str(kind or "").strip().lower()
    old_val = norm_space(old_value)
    new_val = norm_space(new_value)
    if kind not in ("course_code", "course_title", "lecturer", "lecturer_code"):
        return {"ok": False, "error": "Invalid list type"}
    if not old_val:
        return {"ok": False, "error": "Missing original value"}
    if kind != "lecturer" and kind != "lecturer_code" and not new_val:
        return {"ok": False, "error": "New value cannot be empty"}
    if not db_path or not os.path.exists(db_path):
        return {"ok": False, "error": "Database not found"}

    conn = _stm_open_db(db_path, immediate=True)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    tables = {
        r["name"]
        for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    updated_rows = 0

    if kind == "course_code":
        norm_old = clean_course_code(old_val) or old_val.upper()
        norm_new = clean_course_code(new_val) or new_val.upper()
        if "courses" in tables:
            rows = cur.execute("SELECT id, course_code FROM courses").fetchall()
            for r in rows:
                rc = norm_space(r["course_code"]).upper()
                if rc == norm_old or clean_course_code(rc) == norm_old:
                    if rc != norm_new:
                        cur.execute("UPDATE courses SET course_code = ? WHERE id = ?", (norm_new, r["id"]))
                        updated_rows += 1

    elif kind == "course_title":
        old_canon = canonical_title_key(old_val)
        if "courses" in tables:
            rows = cur.execute("SELECT id, course_code, course_title FROM courses").fetchall()
            for r in rows:
                rt = norm_space(r["course_title"])
                cleaned_rt, _ = clean_course_title(rt, clean_course_code(r["course_code"]), [])
                if (
                    rt.lower() == old_val.lower()
                    or cleaned_rt.lower() == old_val.lower()
                    or (old_canon and canonical_title_key(cleaned_rt or rt) == old_canon)
                ):
                    if rt != new_val:
                        cur.execute("UPDATE courses SET course_title = ? WHERE id = ?", (new_val, r["id"]))
                        updated_rows += 1

    elif kind == "lecturer":
        clean_old, _ = clean_lecturer_name(old_val)
        target_old = (clean_old or old_val).lower()
        clean_new, _ = clean_lecturer_name(new_val) if new_val else ("", "")
        final_new = clean_new or new_val

        if "lecturers" in tables:
            cols = [r["name"] for r in cur.execute("PRAGMA table_info(lecturers)").fetchall()]
            name_col = "name" if "name" in cols else ("lecturer_name" if "lecturer_name" in cols else None)
            if name_col:
                try:
                    l_rows = cur.execute(f"SELECT rowid AS _rid, {name_col} AS nm FROM lecturers").fetchall()
                    where_col = "rowid"
                except sqlite3.OperationalError:
                    l_rows = cur.execute(f"SELECT {name_col} AS _rid, {name_col} AS nm FROM lecturers").fetchall()
                    where_col = name_col
                for lr in l_rows:
                    lnm = norm_space(lr["nm"])
                    cnm, _ = clean_lecturer_name(lnm)
                    if lnm.lower() == target_old or (cnm and cnm.lower() == target_old):
                        if not final_new:
                            cur.execute(f"DELETE FROM lecturers WHERE {where_col} = ?", (lr["_rid"],))
                            updated_rows += 1
                        else:
                            try:
                                cur.execute(
                                    f"UPDATE lecturers SET {name_col} = ? WHERE {where_col} = ?",
                                    (final_new, lr["_rid"]),
                                )
                            except sqlite3.IntegrityError:
                                cur.execute(f"DELETE FROM lecturers WHERE {where_col} = ?", (lr["_rid"],))
                            updated_rows += 1

        for tbl in ("settings", "app_settings", "kv_store"):
            if tbl in tables:
                s_cols = [r["name"] for r in cur.execute(f"PRAGMA table_info({tbl})").fetchall()]
                if len(s_cols) >= 2:
                    k_col, v_col = s_cols[0], s_cols[1]
                    for sr in cur.execute(f"SELECT {k_col} AS k, {v_col} AS v FROM {tbl}").fetchall():
                        if "lect" not in str(sr["k"] or "").lower():
                            continue
                        try:
                            arr = json.loads(sr["v"] or "[]")
                        except Exception:
                            continue
                        if isinstance(arr, list):
                            new_arr, seen, changed = [], set(), False
                            for item in arr:
                                if not isinstance(item, str):
                                    continue
                                c_it, _ = clean_lecturer_name(item)
                                if norm_space(item).lower() == target_old or (c_it and c_it.lower() == target_old):
                                    changed = True
                                    if final_new and final_new.lower() not in seen:
                                        seen.add(final_new.lower())
                                        new_arr.append(final_new)
                                else:
                                    val_keep = c_it or norm_space(item)
                                    if val_keep and val_keep.lower() not in seen:
                                        seen.add(val_keep.lower())
                                        new_arr.append(val_keep)
                            if changed:
                                cur.execute(
                                    f"UPDATE {tbl} SET {v_col} = ? WHERE {k_col} = ?",
                                    (json.dumps(new_arr, ensure_ascii=False), sr["k"]),
                                )

        if final_new and "courses" in tables:
            c_cols = {r["name"] for r in cur.execute("PRAGMA table_info(courses)").fetchall()}
            if "instructor" in c_cols:
                for cr in cur.execute("SELECT id, instructor FROM courses WHERE COALESCE(instructor, '') != ''").fetchall():
                    raw_i = cr["instructor"] or ""
                    parts = re.split(r"[,;/|&]+|\s+and\s+", raw_i, flags=re.IGNORECASE)
                    rebuilt, seen_p, changed = [], set(), False
                    for p in parts:
                        p_clean, _ = clean_lecturer_name(p)
                        p_base = p_clean or norm_space(p)
                        if not p_base:
                            continue
                        if p_base.lower() == target_old:
                            changed = True
                            if final_new.lower() not in seen_p:
                                seen_p.add(final_new.lower())
                                rebuilt.append(final_new)
                        else:
                            if p_base.lower() not in seen_p:
                                seen_p.add(p_base.lower())
                                rebuilt.append(p_base)
                    if changed:
                        cur.execute(
                            "UPDATE courses SET instructor = ? WHERE id = ?",
                            (", ".join(rebuilt), cr["id"]),
                        )
                        updated_rows += 1

    elif kind == "lecturer_code":
        norm_old = clean_lecturer_code(old_val) or old_val.upper()
        norm_new = (clean_lecturer_code(new_val) or new_val.upper()) if new_val else ""
        if "courses" in tables:
            c_cols = {r["name"] for r in cur.execute("PRAGMA table_info(courses)").fetchall()}
            if "instructor_code" in c_cols:
                for cr in cur.execute("SELECT id, instructor_code FROM courses").fetchall():
                    rc = norm_space(cr["instructor_code"]).upper()
                    if rc == norm_old or clean_lecturer_code(rc) == norm_old:
                        if rc != norm_new:
                            cur.execute(
                                "UPDATE courses SET instructor_code = ? WHERE id = ?",
                                (norm_new, cr["id"]),
                            )
                            updated_rows += 1

    conn.commit()
    conn.close()
    lists_data = sanitize_and_build_lists(db_path, apply_db_cleanup=False)
    lists_data["ok"] = True
    lists_data["updated_rows"] = updated_rows
    return lists_data
# STM_SMART_4LISTS_EDIT_FN_END

# STM_DEEP_CLEAN_DISTILL_START
import shutil
import unicodedata
from datetime import datetime, timezone, timedelta

_MY_TZ = timezone(timedelta(hours=8))

def _nfkc_space(val) -> str:
    if val is None:
        return ""
    s = unicodedata.normalize("NFKC", str(val))
    return re.sub(r"\s+", " ", s).strip()

def _normalize_semester_std(raw_sem: str) -> str:
    s = _nfkc_space(raw_sem)
    if not s:
        return ""
    low = s.lower()
    if any(k in low for k in ("intensive", "intensif", "year end")) or "密集" in s:
        return "Intensive"
    if re.search(r"\b(?:1st|first)\s*sem|\bsem(?:ester)?\.?\s*1\b", low) or any(k in s for k in ("第一学期", "第一學期", "第1学期", "第1學期", "上学期", "上學期")):
        return "Semester 1"
    if re.search(r"\b(?:2nd|second)\s*sem|\bsem(?:ester)?\.?\s*2\b", low) or any(k in s for k in ("第二学期", "第二學期", "第2学期", "第2學期", "下学期", "下學期")):
        return "Semester 2"
    if re.search(r"\b(?:3rd|third)\s*sem|\bsem(?:ester)?\.?\s*3\b", low) or any(k in s for k in ("第三学期", "第三學期", "第3学期", "第3學期")):
        return "Semester 3"
    return s

def _normalize_dept_std(raw_dept: str) -> str:
    s = _nfkc_space(raw_dept)
    if not s:
        return ""
    low = s.lower().replace("_", " ")
    if low in ("academic", "academic office", "ao"):
        return "Academic Office"
    if low in ("postgraduate", "postgraduate office", "pg", "pgo"):
        return "Postgraduate Office"
    if re.match(r"^tee\s*[-–—:]?\s*(?:chinese|cn|zh|中文)$", low):
        return "TEE - Chinese"
    if re.match(r"^tee\s*[-–—:]?\s*(?:english|en|英文)$", low):
        return "TEE - English"
    if re.match(r"^tee\s*[-–—:]?\s*(?:bm|bahasa|malay|马来文|馬來文)$", low):
        return "TEE - BM"
    return s

def _title_quality_score(t: str) -> int:
    has_lower = bool(re.search(r"[a-z]", t))
    is_shouty = (t == t.upper()) and bool(re.search(r"[A-Z]", t))
    has_amp = "&" in t
    return (10000 if (has_lower and not is_shouty) else 0) + (1000 if not has_amp else 0) + len(t)

def _pick_better_title(existing: str, candidate: str) -> str:
    if not existing:
        return candidate
    if not candidate:
        return existing
    if canonical_title_key(existing) == canonical_title_key(candidate):
        return candidate if _title_quality_score(candidate) > _title_quality_score(existing) else existing
    return existing

def _split_clean_lecturers_with_codes(raw: str):
    """Splits raw instructor string into [(clean_name, extracted_code), ...]."""
    s = _nfkc_space(raw)
    if not s:
        return []
    parts = re.split(r"[,;/|&]+|\s+and\s+", s, flags=re.IGNORECASE)
    out = []
    seen = set()
    for p in parts:
        p = _nfkc_space(p)
        if not p:
            continue
        code = ""
        m_code = re.search(r"\(([A-Za-z]{2,6})\)\s*$", p)
        if m_code:
            code = clean_lecturer_code(m_code.group(1))
            p = _nfkc_space(p[:m_code.start()])
        cname, ccode = clean_lecturer_name(p)
        final_code = code or ccode
        if cname and cname.lower() not in seen:
            seen.add(cname.lower())
            out.append((cname, final_code))
    return out

def _backup_sqlite_consistent(db_path: str) -> str:
    db_dir = os.path.dirname(os.path.abspath(db_path))
    backup_dir = os.path.join(db_dir, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    ts = datetime.now(_MY_TZ).strftime("%Y%m%d_%H%M%S")
    dst_path = os.path.join(backup_dir, f"syllabus_before_deep_clean_{ts}.db")
    src = sqlite3.connect(db_path, timeout=30)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
        chk = dst.execute("PRAGMA integrity_check").fetchone()
        if not chk or str(chk[0]).lower() != "ok":
            raise RuntimeError(f"Backup integrity_check failed: {chk}")
    finally:
        dst.close()
        src.close()
    return dst_path

def deep_clean_and_distill_db(db_path: str, dry_run: bool = False):
    """Performs full DB-level normalization, metadata extraction/backfill, master table deduplication, and catalog distillation."""
    if not db_path or not os.path.exists(db_path):
        return {"ok": False, "error": "Database not found"}

    backup_file = ""
    if not dry_run:
        backup_file = _backup_sqlite_consistent(db_path)

    conn = _stm_open_db(db_path, immediate=True)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    tables = {
        r["name"]
        for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }

    changes = []
    stats = {
        "courses_scanned": 0,
        "courses_updated": 0,
        "fields_normalized": 0,
        "codes_extracted": 0,
        "lecturers_extracted": 0,
        "lecturer_codes_backfilled": 0,
        "titles_standardized": 0,
        "semesters_standardized": 0,
        "departments_standardized": 0,
        "lecturers_table_added": 0,
        "lecturers_table_cleaned": 0,
        "lecturers_table_removed_noise": 0,
    }

    # Gather known clean lecturer names first
    known_lecturers = set()
    lect_to_codes = {}
    if "lecturers" in tables:
        l_cols = [r["name"] for r in cur.execute("PRAGMA table_info(lecturers)").fetchall()]
        name_col = "name" if "name" in l_cols else ("lecturer_name" if "lecturer_name" in l_cols else None)
        code_col = "code" if "code" in l_cols else ("lecturer_code" if "lecturer_code" in l_cols else None)
        if name_col:
            q_cols = f"{name_col} AS nm" + (f", {code_col} AS cd" if code_col else ", '' AS cd")
            for r in cur.execute(f"SELECT {q_cols} FROM lecturers").fetchall():
                for nm, cd in _split_clean_lecturers_with_codes(r["nm"] or ""):
                    known_lecturers.add(nm)
                    if cd:
                        lect_to_codes.setdefault(nm.lower(), set()).add(cd)
                if code_col and r["cd"]:
                    c_std = clean_lecturer_code(r["cd"])
                    for nm, _ in _split_clean_lecturers_with_codes(r["nm"] or ""):
                        if c_std:
                            lect_to_codes.setdefault(nm.lower(), set()).add(c_std)

    canon_best_title = {}
    code_to_titles = {}
    code_to_cat = {}
    code_to_dept = {}

    if "courses" in tables:
        c_cols = {r["name"] for r in cur.execute("PRAGMA table_info(courses)").fetchall()}
        where_active = "1=1"
        if "deleted_at" in c_cols:
            where_active += " AND COALESCE(deleted_at, '') = ''"
        if "is_deleted" in c_cols:
            where_active += " AND COALESCE(is_deleted, 0) = 0"

        course_rows = cur.execute(f"SELECT * FROM courses WHERE {where_active}").fetchall()
        stats["courses_scanned"] = len(course_rows)

        # Pass 1: Build global knowledge maps from existing records
        for r in course_rows:
            raw_inst = r["instructor"] if "instructor" in c_cols else ""
            raw_icode = r["instructor_code"] if "instructor_code" in c_cols else ""
            parsed_lects = _split_clean_lecturers_with_codes(raw_inst)
            std_icode = clean_lecturer_code(raw_icode)
            for nm, ex_cd in parsed_lects:
                known_lecturers.add(nm)
                if ex_cd:
                    lect_to_codes.setdefault(nm.lower(), set()).add(ex_cd)
            if len(parsed_lects) == 1 and std_icode:
                lect_to_codes.setdefault(parsed_lects[0][0].lower(), set()).add(std_icode)

        known_lects_sorted = sorted(known_lecturers, key=len, reverse=True)

        for r in course_rows:
            raw_code = _nfkc_space(r["course_code"] if "course_code" in c_cols else "")
            raw_title = _nfkc_space(r["course_title"] if "course_title" in c_cols else "")
            std_code = clean_course_code(raw_code)
            if not std_code and raw_title:
                m_lead = re.match(r"^([A-Za-z]{2,6}\s*[-_]?\s*\d{2,4}[A-Za-z0-9]{0,3})(?:\s*[:：\-–—|/]+\s*|\s+)(.+)$", raw_title)
                if m_lead:
                    std_code = clean_course_code(m_lead.group(1))
            ctitle, _ = clean_course_title(raw_title, std_code, known_lects_sorted)
            if ctitle:
                tk = canonical_title_key(ctitle)
                if tk:
                    canon_best_title[tk] = _pick_better_title(canon_best_title.get(tk, ""), ctitle)
                if std_code:
                    code_to_titles.setdefault(std_code, set()).add(ctitle)
            if std_code:
                cat_val = _nfkc_space(r["category"] if "category" in c_cols else (r["course_type"] if "course_type" in c_cols else ""))
                dept_val = _normalize_dept_std(r["department"] if "department" in c_cols else "")
                if cat_val:
                    code_to_cat.setdefault(std_code, set()).add(cat_val)
                if dept_val:
                    code_to_dept.setdefault(std_code, set()).add(dept_val)

        # Pass 2: Normalize, extract, and backfill every course row
        for r in course_rows:
            cid = r["id"]
            updates = {}

            orig_code = r["course_code"] if "course_code" in c_cols else ""
            orig_title = r["course_title"] if "course_title" in c_cols else ""
            orig_inst = r["instructor"] if "instructor" in c_cols else ""
            orig_icode = r["instructor_code"] if "instructor_code" in c_cols else ""
            orig_sem = r["semester"] if "semester" in c_cols else ""
            orig_dept = r["department"] if "department" in c_cols else ""

            n_code_raw = _nfkc_space(orig_code)
            n_title_raw = _nfkc_space(orig_title)
            new_code = clean_course_code(n_code_raw) or n_code_raw.upper()

            # Extract leading course code from title if course_code is empty
            if not new_code and n_title_raw:
                m_lead = re.match(r"^([A-Za-z]{2,6}\s*[-_]?\s*\d{2,4}[A-Za-z0-9]{0,3})(?:\s*[:：\-–—|/]+\s*|\s+)(.+)$", n_title_raw)
                if m_lead:
                    cand_c = clean_course_code(m_lead.group(1))
                    if cand_c:
                        new_code = cand_c
                        stats["codes_extracted"] += 1

            # Clean course title & extract embedded lecturer
            ctitle, extracted_lect = clean_course_title(n_title_raw, new_code, known_lects_sorted)
            if ctitle:
                tk = canonical_title_key(ctitle)
                best_t = canon_best_title.get(tk, ctitle)
                new_title = best_t or ctitle
            elif new_code and len(code_to_titles.get(new_code, set())) == 1:
                new_title = next(iter(code_to_titles[new_code]))
            else:
                new_title = ctitle or n_title_raw

            # Clean instructor & extract embedded lecturer code
            parsed_lects = _split_clean_lecturers_with_codes(orig_inst)
            if not parsed_lects and extracted_lect:
                el_clean, el_cd = clean_lecturer_name(extracted_lect)
                if el_clean:
                    parsed_lects = [(el_clean, el_cd)]
                    stats["lecturers_extracted"] += 1

            clean_names = [x[0] for x in parsed_lects]
            new_inst = ", ".join(clean_names) if clean_names else _nfkc_space(orig_inst)

            # Clean or backfill instructor_code
            new_icode = clean_lecturer_code(orig_icode)
            if not new_icode and parsed_lects:
                extracted_codes = [x[1] for x in parsed_lects if x[1]]
                if len(parsed_lects) == 1 and extracted_codes:
                    new_icode = extracted_codes[0]
                    stats["lecturer_codes_backfilled"] += 1
                elif len(parsed_lects) == 1:
                    known_cds = lect_to_codes.get(parsed_lects[0][0].lower(), set())
                    if len(known_cds) == 1:
                        new_icode = next(iter(known_cds))
                        stats["lecturer_codes_backfilled"] += 1

            new_sem = _normalize_semester_std(orig_sem)
            new_dept = _normalize_dept_std(orig_dept)

            field_pairs = [
                ("course_code", orig_code, new_code),
                ("course_title", orig_title, new_title),
                ("instructor", orig_inst, new_inst),
                ("instructor_code", orig_icode, new_icode),
                ("semester", orig_sem, new_sem),
                ("department", orig_dept, new_dept),
            ]
            for fname, old_v, new_v in field_pairs:
                if fname not in c_cols:
                    continue
                old_s = str(old_v or "")
                new_s = str(new_v or "")
                if old_s != new_s:
                    updates[fname] = new_s
                    stats["fields_normalized"] += 1
                    if fname == "course_title":
                        stats["titles_standardized"] += 1
                    elif fname == "semester":
                        stats["semesters_standardized"] += 1
                    elif fname == "department":
                        stats["departments_standardized"] += 1
                    changes.append({
                        "table": "courses",
                        "id": cid,
                        "field": fname,
                        "old": old_s,
                        "new": new_s,
                    })

            # Also normalize NFKC whitespace on programme/notes if present
            for extra_col in ("programme", "programmes", "category", "course_type", "notes"):
                if extra_col in c_cols:
                    ov = str(r[extra_col] or "")
                    nv = _nfkc_space(ov) if extra_col != "notes" else unicodedata.normalize("NFKC", ov).strip()
                    if ov != nv:
                        updates[extra_col] = nv
                        stats["fields_normalized"] += 1
                        changes.append({
                            "table": "courses",
                            "id": cid,
                            "field": extra_col,
                            "old": ov,
                            "new": nv,
                        })

            if updates:
                stats["courses_updated"] += 1
                if not dry_run:
                    set_clause = ", ".join(f"{k} = ?" for k in updates.keys())
                    cur.execute(
                        f"UPDATE courses SET {set_clause} WHERE id = ?",
                        list(updates.values()) + [cid],
                    )

    # Pass 3: Consolidate and deduplicate lecturers master table
    if "lecturers" in tables:
        l_cols = [r["name"] for r in cur.execute("PRAGMA table_info(lecturers)").fetchall()]
        name_col = "name" if "name" in l_cols else ("lecturer_name" if "lecturer_name" in l_cols else None)
        code_col = "code" if "code" in l_cols else ("lecturer_code" if "lecturer_code" in l_cols else None)
        if name_col:
            try:
                l_rows = cur.execute(f"SELECT rowid AS _rid, * FROM lecturers").fetchall()
                id_col = "rowid"
            except sqlite3.OperationalError:
                l_rows = cur.execute(f"SELECT {name_col} AS _rid, * FROM lecturers").fetchall()
                id_col = name_col

            seen_lect_keys = set()
            for lr in l_rows:
                rid = lr["_rid"]
                raw_nm = str(lr[name_col] or "")
                parsed = _split_clean_lecturers_with_codes(raw_nm)
                if not parsed:
                    stats["lecturers_table_removed_noise"] += 1
                    changes.append({"table": "lecturers", "id": rid, "field": name_col, "old": raw_nm, "new": "<REMOVED_NOISE>"})
                    if not dry_run:
                        cur.execute(f"DELETE FROM lecturers WHERE {id_col} = ?", (rid,))
                    continue

                primary_nm, primary_cd = parsed[0]
                lk = primary_nm.lower()
                if lk in seen_lect_keys:
                    stats["lecturers_table_cleaned"] += 1
                    changes.append({"table": "lecturers", "id": rid, "field": name_col, "old": raw_nm, "new": f"<MERGED_DUPLICATE:{primary_nm}>"})
                    if not dry_run:
                        cur.execute(f"DELETE FROM lecturers WHERE {id_col} = ?", (rid,))
                    continue

                seen_lect_keys.add(lk)
                l_upd = {}
                if raw_nm != primary_nm:
                    l_upd[name_col] = primary_nm
                if code_col:
                    cur_cd = clean_lecturer_code(lr[code_col] or "")
                    best_cd = cur_cd or primary_cd or (next(iter(lect_to_codes[lk])) if len(lect_to_codes.get(lk, set())) == 1 else "")
                    if str(lr[code_col] or "") != best_cd:
                        l_upd[code_col] = best_cd
                if l_upd:
                    stats["lecturers_table_cleaned"] += 1
                    for k, v in l_upd.items():
                        changes.append({"table": "lecturers", "id": rid, "field": k, "old": str(lr[k] or ""), "new": v})
                    if not dry_run:
                        set_c = ", ".join(f"{k} = ?" for k in l_upd.keys())
                        cur.execute(f"UPDATE lecturers SET {set_c} WHERE {id_col} = ?", list(l_upd.values()) + [rid])

            # Insert distilled lecturers found in courses.instructor that are missing from lecturers table
            for nm in sorted(known_lecturers):
                if nm.lower() not in seen_lect_keys:
                    if any(_stm_same_person(nm, _b) for _b in _stm_load_deleted_blocklist(conn).get("lecturers", [])):
                        continue
                    seen_lect_keys.add(nm.lower())
                    stats["lecturers_table_added"] += 1
                    changes.append({"table": "lecturers", "id": "NEW", "field": name_col, "old": "", "new": nm})
                    if not dry_run:
                        if code_col and len(lect_to_codes.get(nm.lower(), set())) == 1:
                            cd_ins = next(iter(lect_to_codes[nm.lower()]))
                            cur.execute(f"INSERT INTO lecturers ({name_col}, {code_col}) VALUES (?, ?)", (nm, cd_ins))
                        else:
                            cur.execute(f"INSERT INTO lecturers ({name_col}) VALUES (?)", (nm,))

    if not dry_run:
        conn.commit()
        try:
            cur.execute("ANALYZE;")
            cur.execute("PRAGMA optimize;")
        except Exception:
            pass

    conn.close()

    # Rebuild 4 lists & export distilled course catalog + audit report
    lists_data = sanitize_and_build_lists(db_path, apply_db_cleanup=False)

    db_dir = os.path.dirname(os.path.abspath(db_path))
    catalog_path = os.path.join(db_dir, "distilled_course_catalog.json")
    report_path = os.path.join(db_dir, "db_cleanup_report.json")
    now_iso = datetime.now(_MY_TZ).isoformat()

    distilled_catalog = {
        "generated_at": now_iso,
        "summary": {
            "total_course_codes": len(lists_data.get("course_codes", [])),
            "total_course_titles": len(lists_data.get("course_titles", [])),
            "total_lecturers": len(lists_data.get("lecturers", [])),
            "total_lecturer_codes": len(lists_data.get("lecturer_codes", [])),
        },
        "course_codes": lists_data.get("course_codes", []),
        "course_titles": lists_data.get("course_titles", []),
        "lecturers": lists_data.get("lecturers", []),
        "lecturer_codes": lists_data.get("lecturer_codes", []),
    }

    if not dry_run:
        with open(catalog_path, "w", encoding="utf-8") as f:
            json.dump(distilled_catalog, f, ensure_ascii=False, indent=2)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump({"executed_at": now_iso, "backup_file": backup_file, "stats": stats, "changes": changes}, f, ensure_ascii=False, indent=2)

    lists_data["ok"] = True
    lists_data["dry_run"] = dry_run
    lists_data["backup_file"] = backup_file
    lists_data["catalog_file"] = catalog_path
    lists_data["report_file"] = report_path
    lists_data["stats"] = stats
    lists_data["sample_changes"] = changes[:30]
    return lists_data
# STM_DEEP_CLEAN_DISTILL_END

# === STM_PERSISTENT_LIST_MUTATE_HELPER ===
def _stm_norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip())

def _stm_strip_hon(name: str) -> str:
    s = re.sub(r"\b(?:Rev|Dr|Prof|Ps|Pr|Pd|Pdt|Pendeta|Pastor|Mr|Mrs|Ms|Mdm)\b\.?\s*", "", name or "", flags=re.I)
    s = re.sub(r"(?:牧师|牧師|博士|教授|传道|傳道|老师|老師)$", "", s.strip())
    return re.sub(r"\s+", " ", s).strip()

def _stm_same_person(a: str, b: str) -> bool:
    a1 = _stm_norm_space(a).lower()
    b1 = _stm_norm_space(b).lower()
    if not a1 or not b1:
        return False
    if a1 == b1:
        return True
    ah = _stm_strip_hon(a1).lower()
    bh = _stm_strip_hon(b1).lower()
    return bool(ah and bh and ah == bh)

def _stm_load_deleted_blocklist(conn) -> dict:
    import json as _json
    default_bl = {"course_codes": [], "course_titles": [], "lecturers": [], "lecturer_codes": []}
    try:
        has_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'"
        ).fetchone()
        if not has_tbl:
            return default_bl
        row = conn.execute(
            "SELECT value FROM settings WHERE key = 'stm_smart_lists_deleted_blocklist'"
        ).fetchone()
        val = row[0] if row else None
        if val:
            parsed = _json.loads(val)
            if isinstance(parsed, dict):
                for k in default_bl:
                    if isinstance(parsed.get(k), list):
                        default_bl[k] = [str(x).strip() for x in parsed[k] if str(x).strip()]
    except Exception:
        pass
    return default_bl

def _stm_save_deleted_blocklist(conn, bl: dict):
    import json as _json
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
        payload = _json.dumps(bl, ensure_ascii=False)
        cur = conn.execute(
            "UPDATE settings SET value = ? WHERE key = 'stm_smart_lists_deleted_blocklist'",
            (payload,),
        )
        if cur.rowcount == 0:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('stm_smart_lists_deleted_blocklist', ?)",
                (payload,),
            )
    except Exception:
        pass

def _stm_resolve_db_from_conn(conn_or_path) -> str:
    if isinstance(conn_or_path, (str, Path)):
        return str(conn_or_path)
    try:
        rows = conn_or_path.execute("PRAGMA database_list").fetchall()
        for r in rows:
            nm = r["name"] if hasattr(r, "keys") else r[1]
            fn = r["file"] if hasattr(r, "keys") else r[2]
            if nm == "main" and fn:
                return str(fn)
    except Exception:
        pass
    for cand in ("/app/data/syllabus.db", "data/syllabus.db", "syllabus.db"):
        if Path(cand).exists():
            return cand
    return "/app/data/syllabus.db"


def _stm_migrate_legacy_aliases_once(db_path: str):
    import json as _json
    import sqlite3 as _sqlite3
    import lecturers_store as _ls
    try:
        conn = _sqlite3.connect(str(db_path), timeout=15)
        conn.row_factory = _sqlite3.Row
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "settings" not in tables:
            conn.close()
            return
        rows = conn.execute("SELECT key, value FROM settings WHERE LOWER(key) LIKE '%alias%'").fetchall()
        legacy_groups = []
        for r in rows:
            v = str(r["value"] or "").strip()
            if v.startswith("["):
                try:
                    parsed = _json.loads(v)
                    if isinstance(parsed, list):
                        for g in parsed:
                            if isinstance(g, list):
                                cg = [_stm_norm_space(x) for x in g if _stm_norm_space(x)]
                                if len(cg) >= 2:
                                    legacy_groups.append(cg)
                            elif isinstance(g, str) and "/" in g:
                                cg = [_stm_norm_space(x) for x in g.split("/") if _stm_norm_space(x)]
                                if len(cg) >= 2:
                                    legacy_groups.append(cg)
                except Exception:
                    pass
        conn.close()
        if legacy_groups:
            existing_rows = _ls.list_alias_groups(str(db_path), use_cache=False)
            existing_sets = [{a.lower() for a in g.get("aliases", [])} for g in existing_rows]
            for lg in legacy_groups:
                lg_set = {a.lower() for a in lg}
                if not any(lg_set.issubset(es) for es in existing_sets):
                    _ls.add_alias_group(str(db_path), " / ".join(lg))
    except Exception:
        pass


def _stm_get_core_alias_records(db_path: str) -> list[dict]:
    import lecturers_store as _ls
    _stm_migrate_legacy_aliases_once(str(db_path))
    return _ls.list_alias_groups(str(db_path), use_cache=False)


def _stm_find_alias_setting(conn):
    try:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "lecturer_alias_groups" in tables:
            rows = conn.execute("SELECT id, aliases FROM lecturer_alias_groups ORDER BY id ASC").fetchall()
            groups = []
            for r in rows:
                raw = str(r["aliases"] or "").strip()
                if raw:
                    parts = [_stm_norm_space(x) for x in re.split(r"\s*/\s*", raw) if _stm_norm_space(x)]
                    if len(parts) >= 2:
                        groups.append(parts)
            return "lecturer_alias_groups", groups
    except Exception:
        pass
    return "lecturer_alias_groups", []


def _stm_save_alias_setting(conn, key: str, groups: list):
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS lecturer_alias_groups (id INTEGER PRIMARY KEY AUTOINCREMENT, aliases TEXT NOT NULL)")
        conn.execute("DELETE FROM lecturer_alias_groups")
        for g in (groups or []):
            if isinstance(g, (list, tuple)) and len(g) >= 2:
                clean_g = [str(x).strip() for x in g if str(x).strip()]
                if len(clean_g) >= 2:
                    conn.execute("INSERT INTO lecturer_alias_groups (aliases) VALUES (?)", (" / ".join(clean_g),))
    except Exception:
        pass
    try:
        import lecturers_store as _ls
        if hasattr(_ls, "_invalidate_alias_cache"):
            _ls._invalidate_alias_cache()
    except Exception:
        pass


def _stm_expand_with_aliases(conn, name: str) -> list:
    base = _stm_norm_space(name)
    if not base:
        return []
    _, groups = _stm_find_alias_setting(conn)
    out = [base]
    for grp in groups:
        if any(_stm_same_person(member, base) for member in grp):
            for member in grp:
                if not any(_stm_same_person(member, existing) for existing in out):
                    out.append(member)
    return out


def sync_bilingual_alias_group_to_db(db_path: str, aliases_input) -> dict:
    """Ensures every name in a bilingual alias group exists in lecturers master table and shares the same Lecturer Code."""
    import sqlite3 as _sqlite3

    if isinstance(aliases_input, str):
        raw_parts = re.split(r"\s*[/|｜,，;；=]+\s*", aliases_input)
    elif isinstance(aliases_input, list):
        raw_parts = [str(x) for x in aliases_input]
    else:
        return {"ok": False, "error": "Invalid aliases format"}

    names = []
    for p in raw_parts:
        clean_p = _stm_strip_hon(_stm_norm_space(p))
        if clean_p and not any(_stm_same_person(clean_p, x) for x in names):
            names.append(clean_p)

    if len(names) < 2:
        return {"ok": False, "error": "Please provide at least 2 names separated by / (e.g., 吴慧芬 / Elaine Goh)."}

    conn = _stm_open_db(str(db_path), immediate=True)
    shared_code = ""
    added_count = 0
    try:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

        # 1. Remove these names from deleted blocklist so they appear in 5 Cleaned Lists
        bl = _stm_load_deleted_blocklist(conn)
        bl["lecturers"] = [x for x in bl["lecturers"] if not any(_stm_same_person(x, nm) for nm in names)]
        _stm_save_deleted_blocklist(conn, bl)

        # 2. Find any existing Lecturer Code among group members (from lecturers or courses)
        if "lecturers" in tables:
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(lecturers)").fetchall()]
            name_col = "name" if "name" in cols else ("lecturer_name" if "lecturer_name" in cols else None)
            code_col = next((c for c in ("code", "lecturer_code", "initials") if c in cols), None)
            if name_col and not code_col:
                conn.execute("ALTER TABLE lecturers ADD COLUMN code TEXT DEFAULT ''")
                code_col = "code"
            if name_col and code_col:
                l_rows = conn.execute(f"SELECT rowid AS _rid, {name_col} AS _nm, {code_col} AS _cd FROM lecturers").fetchall()
                for lr in l_rows:
                    if any(_stm_same_person(lr["_nm"], nm) for nm in names):
                        cd = str(lr["_cd"] or "").strip().upper()
                        if cd and not shared_code:
                            shared_code = cd

        if not shared_code and "courses" in tables:
            c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
            if "instructor" in c_cols and "instructor_code" in c_cols:
                for cr in conn.execute("SELECT instructor, instructor_code FROM courses WHERE COALESCE(instructor_code,'') != ''").fetchall():
                    c_names = [x.strip() for x in re.split(r"\s*[,;/]\s*", str(cr["instructor"] or "")) if x.strip()]
                    c_codes = [x.strip().upper() for x in re.split(r"\s*[,;/]\s*", str(cr["instructor_code"] or ""))]
                    for idx, cn in enumerate(c_names):
                        if any(_stm_same_person(cn, nm) for nm in names) and idx < len(c_codes) and c_codes[idx]:
                            shared_code = c_codes[idx]
                            break
                    if shared_code:
                        break

        # 3. Ensure all aliases exist in lecturers table and share shared_code
        if "lecturers" in tables:
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(lecturers)").fetchall()]
            name_col = "name" if "name" in cols else ("lecturer_name" if "lecturer_name" in cols else None)
            code_col = next((c for c in ("code", "lecturer_code", "initials") if c in cols), None)
            if name_col:
                l_rows = conn.execute(f"SELECT rowid AS _rid, {name_col} AS _nm FROM lecturers").fetchall()
                for nm in names:
                    matched_rids = [lr["_rid"] for lr in l_rows if _stm_same_person(lr["_nm"], nm)]
                    if matched_rids:
                        if code_col and shared_code:
                            for rid in matched_rids:
                                conn.execute(f"UPDATE lecturers SET {code_col} = ? WHERE rowid = ?", (shared_code, rid))
                    else:
                        if code_col and shared_code:
                            conn.execute(f"INSERT OR IGNORE INTO lecturers ({name_col}, {code_col}) VALUES (?, ?)", (nm, shared_code))
                        else:
                            conn.execute(f"INSERT OR IGNORE INTO lecturers ({name_col}) VALUES (?)", (nm,))
                        added_count += 1

        # 4. Backfill missing instructor_code on courses for these alias names
        if shared_code and "courses" in tables:
            c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
            if "instructor" in c_cols and "instructor_code" in c_cols:
                for cr in conn.execute("SELECT id, instructor, instructor_code FROM courses WHERE COALESCE(instructor,'') != ''").fetchall():
                    c_names = [x.strip() for x in re.split(r"\s*[,;/]\s*", str(cr["instructor"] or "")) if x.strip()]
                    if not any(any(_stm_same_person(cn, nm) for nm in names) for cn in c_names):
                        continue
                    c_codes = [x.strip().upper() for x in re.split(r"\s*[,;/]\s*", str(cr["instructor_code"] or ""))]
                    while len(c_codes) < len(c_names):
                        c_codes.append("")
                    changed = False
                    for idx, cn in enumerate(c_names):
                        if any(_stm_same_person(cn, nm) for nm in names) and not c_codes[idx]:
                            c_codes[idx] = shared_code
                            changed = True
                    if changed:
                        while c_codes and not c_codes[-1]:
                            c_codes.pop()
                        conn.execute("UPDATE courses SET instructor_code = ? WHERE id = ?", (", ".join(c_codes), cr["id"]))

        if getattr(conn, "in_transaction", False):


            conn.execute("COMMIT;")
    except Exception:
        if getattr(conn, "in_transaction", False):
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
        raise
    finally:
        conn.close()

    return {"ok": True, "aliases": names, "shared_code": shared_code, "added_lecturers": added_count}


def manage_bilingual_aliases(db_path: str, action: str, aliases_str: str = "", group_index: int = -1) -> dict:
    import lecturers_store as _ls

    db_s = str(db_path)
    act = (action or "get").strip().lower()
    recs = _stm_get_core_alias_records(db_s)

    if act == "add":
        raw_parts = re.split(r"\s*[/|｜,，;；=]+\s*", aliases_str or "")
        clean_parts = []
        for p in raw_parts:
            cp = _stm_strip_hon(_stm_norm_space(p))
            if cp and not any(_stm_same_person(cp, x) for x in clean_parts):
                clean_parts.append(cp)
        if len(clean_parts) < 2:
            return {"ok": False, "error": "Enter at least 2 names separated by / (e.g., 吴慧芬 / Elaine Goh)."}

        ok, msg = _ls.add_alias_group(db_s, " / ".join(clean_parts))
        if not ok:
            return {"ok": False, "error": msg}

        updated_recs = _stm_get_core_alias_records(db_s)
        merged_grp = clean_parts
        for r in updated_recs:
            als = r.get("aliases") or []
            if any(any(_stm_same_person(a, cp) for cp in clean_parts) for a in als):
                merged_grp = als
                break

        sync_res = sync_bilingual_alias_group_to_db(db_s, merged_grp)
        fresh_lists = get_fresh_filtered_lists(db_s)
        all_groups = [r["aliases"] for r in updated_recs if len(r.get("aliases") or []) >= 2]
        return {
            "ok": True,
            "message": "Linked: " + " / ".join(merged_grp) + (f" (Code: {sync_res['shared_code']})" if sync_res.get("shared_code") else ""),
            "alias_groups": all_groups,
            "lists": fresh_lists,
        }

    elif act in ("delete", "remove", "unlink"):
        target_id = None
        if 0 <= group_index < len(recs):
            target_id = recs[group_index]["id"]
        elif aliases_str:
            target_parts = [_stm_strip_hon(_stm_norm_space(x)) for x in re.split(r"\s*[/|｜,，;；=]+\s*", aliases_str) if _stm_norm_space(x)]
            for r in recs:
                g = r.get("aliases") or []
                if len(g) == len(target_parts) and all(any(_stm_same_person(gm, tp) for tp in target_parts) for gm in g):
                    target_id = r["id"]
                    break
        if target_id is not None:
            _ls.delete_alias_group(db_s, int(target_id))

        updated_recs = _stm_get_core_alias_records(db_s)
        all_groups = [r["aliases"] for r in updated_recs if len(r.get("aliases") or []) >= 2]
        fresh_lists = get_fresh_filtered_lists(db_s)
        return {
            "ok": True,
            "message": "Unlinked alias group",
            "alias_groups": all_groups,
            "lists": fresh_lists,
        }

    all_groups = [r["aliases"] for r in recs if len(r.get("aliases") or []) >= 2]
    return {"ok": True, "alias_groups": all_groups}


def enrich_lists_with_aliases(db_path: str, lists_data: dict) -> dict:
    if not isinstance(lists_data, dict):
        return lists_data
    try:
        recs = _stm_get_core_alias_records(str(db_path))
        groups = [r["aliases"] for r in recs if len(r.get("aliases") or []) >= 2]
    except Exception:
        groups = []
    lists_data["alias_groups"] = groups
    return lists_data


def filter_lists_with_blocklist(db_path: str, lists_data: dict) -> dict:
    import sqlite3 as _sqlite3
    if not isinstance(lists_data, dict):
        return lists_data
    try:
        conn = _sqlite3.connect(str(db_path), timeout=15)
        conn.row_factory = _sqlite3.Row
        bl = _stm_load_deleted_blocklist(conn)
        conn.close()
    except Exception:
        return enrich_lists_with_aliases(db_path, lists_data)

    del_codes = {x.upper() for x in bl.get("course_codes", [])}
    del_titles = {_stm_norm_space(x).lower() for x in bl.get("course_titles", [])}
    del_lects = bl.get("lecturers", [])
    del_lcodes = {x.upper() for x in bl.get("lecturer_codes", [])}

    if del_codes and isinstance(lists_data.get("course_codes"), list):
        lists_data["course_codes"] = [
            item for item in lists_data["course_codes"]
            if (item.get("code") if isinstance(item, dict) else str(item)).strip().upper() not in del_codes
        ]

    if del_titles and isinstance(lists_data.get("course_titles"), list):
        lists_data["course_titles"] = [
            item for item in lists_data["course_titles"]
            if _stm_norm_space(item.get("title") if isinstance(item, dict) else str(item)).lower() not in del_titles
        ]

    if del_lects and isinstance(lists_data.get("lecturers"), list):
        new_lc = []
        for item in lists_data["lecturers"]:
            if isinstance(item, dict):
                nm = str(item.get("name") or item.get("lecturer") or "").strip()
            else:
                nm = re.sub(r"\s*\([A-Za-z0-9]{1,10}\)\s*$", "", str(item)).strip()
            if not any(_stm_same_person(nm, d) for d in del_lects):
                new_lc.append(item)
        lists_data["lecturers"] = new_lc

    if del_lcodes and isinstance(lists_data.get("lecturer_codes"), list):
        lists_data["lecturer_codes"] = [
            item for item in lists_data["lecturer_codes"]
            if (item.get("code") if isinstance(item, dict) else str(item).split()[0]).strip().upper() not in del_lcodes
        ]

    return enrich_lists_with_aliases(db_path, lists_data)

def set_lecturer_code_in_db(db_path: str, lecturer_name: str, new_code: str) -> dict:
    import json as _json
    import sqlite3 as _sqlite3

    raw_name = _stm_norm_space(lecturer_name)
    code_clean = re.sub(r"\s+", "", (new_code or "").strip()).upper()
    if not raw_name:
        return {"ok": False, "error": "Lecturer name is required."}
    if len(code_clean) > 12:
        return {"ok": False, "error": "Lecturer code must be 12 characters or less."}

    conn = _sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = _sqlite3.Row
    updated_lecturers = 0
    updated_courses = 0
    try:
        # Expand to all bilingual aliases of this lecturer so all share the same code
        target_names = _stm_expand_with_aliases(conn, raw_name)
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}

        if "lecturers" in tables:
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(lecturers)").fetchall()]
            name_col = "name" if "name" in cols else ("lecturer_name" if "lecturer_name" in cols else None)
            code_col = next((c for c in ("code", "lecturer_code", "initials") if c in cols), None)
            if name_col and not code_col:
                conn.execute("ALTER TABLE lecturers ADD COLUMN code TEXT DEFAULT ''")
                code_col = "code"
            if name_col and code_col:
                l_rows = conn.execute(f"SELECT rowid AS _rid, {name_col} AS _nm FROM lecturers").fetchall()
                matched_rids = [
                    r["_rid"] for r in l_rows
                    if any(_stm_same_person(r["_nm"], tn) for tn in target_names)
                ]
                if matched_rids:
                    for rid in matched_rids:
                        conn.execute(f"UPDATE lecturers SET {code_col} = ? WHERE rowid = ?", (code_clean, rid))
                    updated_lecturers = len(matched_rids)
                elif code_clean:
                    conn.execute(f"INSERT INTO lecturers ({name_col}, {code_col}) VALUES (?, ?)", (raw_name, code_clean))
                    updated_lecturers = 1

        if "courses" in tables:
            c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
            if "instructor" in c_cols and "instructor_code" in c_cols:
                where_del = "WHERE COALESCE(deleted_at,'')=''" if "deleted_at" in c_cols else ""
                for r in conn.execute(f"SELECT id, instructor, instructor_code FROM courses {where_del}").fetchall():
                    inst_str = str(r["instructor"] or "").strip()
                    if not inst_str:
                        continue
                    names = [x.strip() for x in re.split(r"\s*[,;/]\s*", inst_str) if x.strip()]
                    if not any(any(_stm_same_person(n, tn) for tn in target_names) for n in names):
                        continue
                    code_str = str(r["instructor_code"] or "").strip()
                    codes = [x.strip() for x in re.split(r"\s*[,;/]\s*", code_str)] if code_str else []
                    while len(codes) < len(names):
                        codes.append("")
                    for idx, n in enumerate(names):
                        if any(_stm_same_person(n, tn) for tn in target_names):
                            codes[idx] = code_clean
                    while codes and not codes[-1]:
                        codes.pop()
                    new_code_str = ", ".join(codes) if any(codes) else ""
                    if new_code_str != code_str:
                        conn.execute("UPDATE courses SET instructor_code = ? WHERE id = ?", (new_code_str, r["id"]))
                        updated_courses += 1

        if "settings" in tables:
            for sr in conn.execute("SELECT key, value FROM settings").fetchall():
                val = sr["value"]
                if not val or not isinstance(val, str) or val.lstrip()[:1] not in "[{":
                    continue
                try:
                    parsed = _json.loads(val)
                except Exception:
                    continue
                changed = False
                if isinstance(parsed, list):
                    for entry in parsed:
                        if isinstance(entry, dict):
                            nm = entry.get("name") or entry.get("lecturer") or entry.get("instructor") or ""
                            if any(_stm_same_person(nm, tn) for tn in target_names):
                                entry["code"] = code_clean
                                changed = True
                elif isinstance(parsed, dict):
                    for k_nm in list(parsed.keys()):
                        if any(_stm_same_person(k_nm, tn) for tn in target_names) and isinstance(parsed[k_nm], str):
                            parsed[k_nm] = code_clean
                            changed = True
                if changed:
                    conn.execute("UPDATE settings SET value = ? WHERE key = ?", (_json.dumps(parsed, ensure_ascii=False), sr["key"]))

        if getattr(conn, "in_transaction", False):


            conn.execute("COMMIT;")
    except Exception:
        if getattr(conn, "in_transaction", False):
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
        raise
    finally:
        conn.close()

    lists_data = get_fresh_filtered_lists(db_path)
    return {
        "ok": True,
        "lecturer": raw_name,
        "lecturer_code": code_clean,
        "updated_lecturers": updated_lecturers,
        "updated_courses": updated_courses,
        "lists": lists_data,
    }

def sync_multi_lecturer_codes_on_course_save(db_path: str, raw_instructor: str, raw_instructor_code: str) -> dict:
    import sqlite3 as _sqlite3

    inst_raw = (raw_instructor or "").strip()
    code_raw = (raw_instructor_code or "").strip()
    if not inst_raw:
        return {"ok": True, "pairs": []}

    names = [_stm_norm_space(x) for x in re.split(r"\s*[,;/]\s*", inst_raw) if x.strip()]
    codes = [re.sub(r"\s+", "", x).upper() for x in re.split(r"\s*[,;/]\s*", code_raw)] if code_raw else []
    if not names:
        return {"ok": True, "pairs": []}

    conn = _sqlite3.connect(str(db_path), timeout=15)
    conn.row_factory = _sqlite3.Row
    resolved_codes = []
    try:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        existing_map = {}

        if "lecturers" in tables:
            cols = [r["name"] for r in conn.execute("PRAGMA table_info(lecturers)").fetchall()]
            name_col = "name" if "name" in cols else ("lecturer_name" if "lecturer_name" in cols else None)
            code_col = next((c for c in ("code", "lecturer_code", "initials") if c in cols), None)
            if name_col and not code_col:
                conn.execute("ALTER TABLE lecturers ADD COLUMN code TEXT DEFAULT ''")
                code_col = "code"
            if name_col and code_col:
                if len(names) > 1:
                    for lr in conn.execute(f"SELECT rowid AS _rid, {name_col} AS _nm FROM lecturers").fetchall():
                        nm_val = str(lr["_nm"] or "").strip()
                        if any(sep in nm_val for sep in (",", ";", "/")):
                            parts = [x.strip() for x in re.split(r"\s*[,;/]\s*", nm_val) if x.strip()]
                            if len(parts) == len(names) and all(_stm_same_person(parts[i], names[i]) for i in range(len(names))):
                                conn.execute("DELETE FROM lecturers WHERE rowid = ?", (lr["_rid"],))

                for lr in conn.execute(f"SELECT {name_col} AS _nm, {code_col} AS _cd FROM lecturers").fetchall():
                    nm_v = str(lr["_nm"] or "").strip()
                    cd_v = str(lr["_cd"] or "").strip().upper()
                    if nm_v and cd_v:
                        for al in _stm_expand_with_aliases(conn, nm_v):
                            existing_map[al.lower()] = cd_v
                            existing_map[_stm_strip_hon(al).lower()] = cd_v

        for idx, nm in enumerate(names):
            typed_cd = codes[idx] if idx < len(codes) else ""
            if typed_cd:
                resolved_codes.append(typed_cd)
            else:
                resolved_codes.append(existing_map.get(nm.lower()) or existing_map.get(_stm_strip_hon(nm).lower()) or "")

        if "courses" in tables and any(resolved_codes):
            c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
            if "instructor" in c_cols and "instructor_code" in c_cols:
                trimmed = resolved_codes[:]
                while trimmed and not trimmed[-1]:
                    trimmed.pop()
                final_code_str = ", ".join(trimmed) if len(names) > 1 else (trimmed[0] if trimmed else "")
                where_del = "WHERE COALESCE(deleted_at,'')=''" if "deleted_at" in c_cols else ""
                for cr in conn.execute(f"SELECT id, instructor, instructor_code FROM courses {where_del}").fetchall():
                    c_inst = str(cr["instructor"] or "").strip()
                    c_parts = [x.strip() for x in re.split(r"\s*[,;/]\s*", c_inst) if x.strip()]
                    if len(c_parts) == len(names) and all(_stm_same_person(c_parts[i], names[i]) for i in range(len(names))):
                        cur_c_code = str(cr["instructor_code"] or "").strip()
                        if cur_c_code != final_code_str and (not cur_c_code or "," not in cur_c_code or code_raw):
                            conn.execute("UPDATE courses SET instructor_code = ? WHERE id = ?", (final_code_str, cr["id"]))

        if getattr(conn, "in_transaction", False):


            conn.execute("COMMIT;")
    except Exception:
        if getattr(conn, "in_transaction", False):
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
        raise
    finally:
        conn.close()

    for idx, nm in enumerate(names):
        if idx < len(codes) and codes[idx]:
            set_lecturer_code_in_db(db_path, nm, codes[idx])

    return {"ok": True, "pairs": [{"lecturer": names[i], "code": resolved_codes[i]} for i in range(len(names))]}

def get_fresh_filtered_lists(db_path: str) -> dict:
    if "sanitize_and_build_lists" in globals():
        try:
            res = sanitize_and_build_lists(str(db_path), apply_db_cleanup=False)
            return filter_lists_with_blocklist(str(db_path), res)
        except Exception:
            pass
    return enrich_lists_with_aliases(str(db_path), {"course_codes": [], "course_titles": [], "lecturers": [], "lecturer_codes": []})

def mutate_smart_list_item(db_path: str, list_type: str, action: str, old_value: str, new_value: str = "", extra_name: str = "") -> dict:
    import time as _time
    import sqlite3 as _sq
    last_err = None
    for _attempt in range(12):
        try:
            return _mutate_smart_list_item_impl(db_path, list_type, action, old_value, new_value, extra_name)
        except _sq.OperationalError as _oe:
            last_err = _oe
            if "locked" in str(_oe).lower() or "busy" in str(_oe).lower():
                _time.sleep(0.25 * (_attempt + 1))
                continue
            return {"ok": False, "error": f"Database error: {_oe}"}
        except Exception as _ex:
            return {"ok": False, "error": str(_ex)}
    return {"ok": False, "error": f"Database busy, please try again ({last_err})"}

def _mutate_smart_list_item_impl(db_path: str, list_type: str, action: str, old_value: str, new_value: str = "", extra_name: str = "") -> dict:
    import json as _json
    import sqlite3 as _sqlite3

    lt = (list_type or "").strip().lower()
    act = (action or "").strip().lower()
    old_v = _stm_norm_space(old_value)
    new_v = _stm_norm_space(new_value)

    if lt not in ("course_codes", "course_titles", "lecturers", "lecturer_codes"):
        return {"ok": False, "error": f"Unknown list_type: {lt}"}
    if act not in ("delete", "edit", "rename", "merge"):
        return {"ok": False, "error": f"Unknown action: {act}"}
    if not old_v:
        return {"ok": False, "error": "Source item is required."}
    if act != "delete" and not new_v and lt != "lecturer_codes":
        return {"ok": False, "error": "Target item cannot be empty."}
    if act != "delete" and old_v.lower() == new_v.lower() and lt != "lecturer_codes":
        return {"ok": False, "error": "Source and target are identical."}

    if lt == "lecturer_codes" and act != "delete":
        target_lect = _stm_norm_space(extra_name)
        if not target_lect:
            return {"ok": False, "error": "Lecturer name is required to edit lecturer code."}
        res = set_lecturer_code_in_db(db_path, target_lect, new_v)
        res["message"] = f"Updated code for {target_lect} → {new_v.upper() or '(cleared)'}"
        return res

    conn = _stm_open_db(str(db_path), immediate=True)
    affected_courses = 0
    affected_master = 0

    try:
        tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        bl = _stm_load_deleted_blocklist(conn)

        # ------------------------------------------------------------------
        # A. LECTURERS (delete or rename/merge)
        # ------------------------------------------------------------------
        if lt == "lecturers":
            old_clean = re.sub(r"\s*\([A-Za-z0-9]{1,10}\)\s*$", "", old_v).strip()
            new_clean = re.sub(r"\s*\([A-Za-z0-9]{1,10}\)\s*$", "", new_v).strip()

            if "lecturers" in tables:
                cols = [r["name"] for r in conn.execute("PRAGMA table_info(lecturers)").fetchall()]
                name_col = "name" if "name" in cols else ("lecturer_name" if "lecturer_name" in cols else None)
                code_col = next((c for c in ("code", "lecturer_code", "initials") if c in cols), None)
                if name_col:
                    q_cd = f", {code_col} AS _cd" if code_col else ", '' AS _cd"
                    l_rows = conn.execute(f"SELECT rowid AS _rid, {name_col} AS _nm {q_cd} FROM lecturers").fetchall()
                    if act == "delete":
                        for r in l_rows:
                            if _stm_same_person(r["_nm"], old_clean):
                                conn.execute("DELETE FROM lecturers WHERE rowid = ?", (r["_rid"],))
                                affected_master += 1
                    else:
                        existing_dst = next((r for r in l_rows if _stm_same_person(r["_nm"], new_clean)), None)
                        src_rows = [r for r in l_rows if _stm_same_person(r["_nm"], old_clean)]
                        inherited_code = ""
                        for sr in src_rows:
                            if sr["_cd"] and not inherited_code:
                                inherited_code = str(sr["_cd"]).strip().upper()
                        if existing_dst:
                            if code_col and inherited_code and not str(existing_dst["_cd"] or "").strip():
                                conn.execute(f"UPDATE lecturers SET {code_col} = ? WHERE rowid = ?", (inherited_code, existing_dst["_rid"]))
                            for sr in src_rows:
                                if sr["_rid"] != existing_dst["_rid"]:
                                    conn.execute("DELETE FROM lecturers WHERE rowid = ?", (sr["_rid"],))
                                    affected_master += 1
                        elif src_rows:
                            keep_rid = src_rows[0]["_rid"]
                            conn.execute(f"UPDATE lecturers SET {name_col} = ? WHERE rowid = ?", (new_clean, keep_rid))
                            affected_master += 1
                            for extra_sr in src_rows[1:]:
                                conn.execute("DELETE FROM lecturers WHERE rowid = ?", (extra_sr["_rid"],))

            if "courses" in tables:
                c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
                if "instructor" in c_cols:
                    has_icode = "instructor_code" in c_cols
                    sel_sql = "SELECT id, instructor" + (", instructor_code" if has_icode else "") + " FROM courses"
                    for cr in conn.execute(sel_sql).fetchall():
                        inst_s = str(cr["instructor"] or "").strip()
                        if not inst_s:
                            continue
                        names = [x.strip() for x in re.split(r"\s*[,;/]\s*", inst_s) if x.strip()]
                        if not any(_stm_same_person(n, old_clean) for n in names):
                            continue
                        codes = [x.strip() for x in re.split(r"\s*[,;/]\s*", str(cr["instructor_code"] or ""))] if has_icode else []
                        while len(codes) < len(names):
                            codes.append("")

                        new_names = []
                        new_codes = []
                        seen_n = set()
                        for idx, n in enumerate(names):
                            cd = codes[idx] if idx < len(codes) else ""
                            if _stm_same_person(n, old_clean):
                                if act == "delete":
                                    continue
                                target_n = new_clean
                            else:
                                target_n = n
                            key_n = _stm_strip_hon(target_n).lower() or target_n.lower()
                            if key_n not in seen_n:
                                seen_n.add(key_n)
                                new_names.append(target_n)
                                new_codes.append(cd)

                        while new_codes and not new_codes[-1]:
                            new_codes.pop()
                        upd_inst = ", ".join(new_names)
                        upd_icode = ", ".join(new_codes) if any(new_codes) else ""

                        if has_icode:
                            conn.execute("UPDATE courses SET instructor = ?, instructor_code = ? WHERE id = ?", (upd_inst, upd_icode, cr["id"]))
                        else:
                            conn.execute("UPDATE courses SET instructor = ? WHERE id = ?", (upd_inst, cr["id"]))
                        affected_courses += 1

            # Also update alias groups if a lecturer was deleted or renamed/merged
            akey, agroups = _stm_find_alias_setting(conn)
            if agroups:
                next_agroups = []
                for g in agroups:
                    ng = []
                    for m in g:
                        if _stm_same_person(m, old_clean):
                            if act != "delete" and not any(_stm_same_person(new_clean, x) for x in ng):
                                ng.append(new_clean)
                        else:
                            if not any(_stm_same_person(m, x) for x in ng):
                                ng.append(m)
                    if len(ng) >= 2:
                        next_agroups.append(ng)
                _stm_save_alias_setting(conn, akey, next_agroups)

            if "settings" in tables:
                for sr in conn.execute("SELECT key, value FROM settings").fetchall():
                    if sr["key"] == akey:
                        continue
                    val = sr["value"]
                    if not val or not isinstance(val, str) or val.lstrip()[:1] != "[":
                        continue
                    try:
                        arr = _json.loads(val)
                    except Exception:
                        continue
                    if not isinstance(arr, list):
                        continue
                    changed = False
                    next_arr = []
                    for item in arr:
                        if isinstance(item, str) and _stm_same_person(item, old_clean):
                            changed = True
                            if act != "delete" and not any(_stm_same_person(x, new_clean) for x in next_arr if isinstance(x, str)):
                                next_arr.append(new_clean)
                        elif isinstance(item, dict) and _stm_same_person(item.get("name") or item.get("lecturer") or "", old_clean):
                            changed = True
                            if act != "delete":
                                item["name"] = new_clean
                                next_arr.append(item)
                        else:
                            next_arr.append(item)
                    if changed:
                        conn.execute("UPDATE settings SET value = ? WHERE key = ?", (_json.dumps(next_arr, ensure_ascii=False), sr["key"]))

            if act == "delete":
                if not any(_stm_same_person(x, old_clean) for x in bl["lecturers"]):
                    bl["lecturers"].append(old_clean)
            else:
                if not _stm_same_person(old_clean, new_clean) and not any(_stm_same_person(x, old_clean) for x in bl["lecturers"]):
                    bl["lecturers"].append(old_clean)
                bl["lecturers"] = [x for x in bl["lecturers"] if not _stm_same_person(x, new_clean)]
            _stm_save_deleted_blocklist(conn, bl)

        # ------------------------------------------------------------------
        # B. COURSE CODES (delete or rename/merge)
        # ------------------------------------------------------------------
        elif lt == "course_codes":
            old_c = re.sub(r"\s+", "", old_v).upper()
            new_c = re.sub(r"\s+", "", new_v).upper()
            if "courses" in tables:
                c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
                if "course_code" in c_cols:
                    for cr in conn.execute("SELECT id, course_code FROM courses").fetchall():
                        cur_c = re.sub(r"\s+", "", str(cr["course_code"] or "")).upper()
                        if cur_c == old_c:
                            conn.execute("UPDATE courses SET course_code = ? WHERE id = ?", ("" if act == "delete" else new_c, cr["id"]))
                            affected_courses += 1
            if act == "delete":
                if old_c not in bl["course_codes"]:
                    bl["course_codes"].append(old_c)
            else:
                if old_c != new_c and old_c not in bl["course_codes"]:
                    bl["course_codes"].append(old_c)
                bl["course_codes"] = [x for x in bl["course_codes"] if x.upper() != new_c]
            _stm_save_deleted_blocklist(conn, bl)

        # ------------------------------------------------------------------
        # C. COURSE TITLES (delete or rename/merge)
        # ------------------------------------------------------------------
        elif lt == "course_titles":
            old_t_low = old_v.lower()
            if "courses" in tables:
                c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
                if "course_title" in c_cols:
                    dst_code = ""
                    if act != "delete" and "course_code" in c_cols:
                        for cr in conn.execute("SELECT course_code, course_title FROM courses").fetchall():
                            if _stm_norm_space(cr["course_title"] or "").lower() == new_v.lower() and (cr["course_code"] or "").strip():
                                dst_code = str(cr["course_code"]).strip().upper()
                                break
                    for cr in conn.execute("SELECT id, course_title" + (", course_code" if "course_code" in c_cols else "") + " FROM courses").fetchall():
                        cur_t = _stm_norm_space(cr["course_title"] or "")
                        if cur_t.lower() == old_t_low:
                            if act == "delete":
                                conn.execute("UPDATE courses SET course_title = '' WHERE id = ?", (cr["id"],))
                            else:
                                if "course_code" in c_cols and dst_code and not (cr["course_code"] or "").strip():
                                    conn.execute("UPDATE courses SET course_title = ?, course_code = ? WHERE id = ?", (new_v, dst_code, cr["id"]))
                                else:
                                    conn.execute("UPDATE courses SET course_title = ? WHERE id = ?", (new_v, cr["id"]))
                            affected_courses += 1
            if act == "delete":
                if not any(x.lower() == old_t_low for x in bl["course_titles"]):
                    bl["course_titles"].append(old_v)
            else:
                if old_t_low != new_v.lower() and not any(x.lower() == old_t_low for x in bl["course_titles"]):
                    bl["course_titles"].append(old_v)
                bl["course_titles"] = [x for x in bl["course_titles"] if x.lower() != new_v.lower()]
            _stm_save_deleted_blocklist(conn, bl)

        # ------------------------------------------------------------------
        # D. LECTURER CODES (delete)
        # ------------------------------------------------------------------
        elif lt == "lecturer_codes" and act == "delete":
            old_lc = old_v.upper()
            if "lecturers" in tables:
                cols = [r["name"] for r in conn.execute("PRAGMA table_info(lecturers)").fetchall()]
                code_col = next((c for c in ("code", "lecturer_code", "initials") if c in cols), None)
                if code_col:
                    conn.execute(f"UPDATE lecturers SET {code_col} = '' WHERE UPPER(TRIM({code_col})) = ?", (old_lc,))
            if "courses" in tables:
                c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(courses)").fetchall()}
                if "instructor_code" in c_cols:
                    for cr in conn.execute("SELECT id, instructor_code FROM courses").fetchall():
                        parts = [x.strip() for x in re.split(r"\s*[,;/]\s*", str(cr["instructor_code"] or ""))]
                        if any(p.upper() == old_lc for p in parts):
                            cleaned_p = ["" if p.upper() == old_lc else p for p in parts]
                            while cleaned_p and not cleaned_p[-1]:
                                cleaned_p.pop()
                            conn.execute("UPDATE courses SET instructor_code = ? WHERE id = ?", (", ".join(cleaned_p) if any(cleaned_p) else "", cr["id"]))
                            affected_courses += 1
            if old_lc not in bl["lecturer_codes"]:
                bl["lecturer_codes"].append(old_lc)
            _stm_save_deleted_blocklist(conn, bl)

        if getattr(conn, "in_transaction", False):


            conn.execute("COMMIT;")
    except Exception:
        if getattr(conn, "in_transaction", False):
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
        raise
    finally:
        conn.close()

    # Sync core admin_tools.merge_lecturers & lecturer_alias_groups when merging/renaming lecturers
    if lt == "lecturers":
        try:
            import admin_tools as _at
            import lecturers_store as _ls
            _old_c = re.sub(r"\s*\([A-Za-z0-9]{1,10}\)\s*$", "", old_v).strip()
            _new_c = re.sub(r"\s*\([A-Za-z0-9]{1,10}\)\s*$", "", new_v).strip()
            if act != "delete" and _old_c and _new_c and _old_c != _new_c:
                _at.merge_lecturers(str(db_path), _old_c, _new_c)
            for _rec in _ls.list_alias_groups(str(db_path), use_cache=False):
                _als = _rec.get("aliases") or []
                if any(_stm_same_person(x, _old_c) for x in _als):
                    _next_als = []
                    _seen_a = set()
                    for _x in _als:
                        if _stm_same_person(_x, _old_c):
                            if act == "delete":
                                continue
                            _rep = _new_c
                        else:
                            _rep = _x
                        if _rep and _rep.lower() not in _seen_a:
                            _seen_a.add(_rep.lower())
                            _next_als.append(_rep)
                    _ls.delete_alias_group(str(db_path), int(_rec["id"]))
                    if len(_next_als) >= 2:
                        _ls.add_alias_group(str(db_path), " / ".join(_next_als))
        except Exception:
            pass

    fresh_lists = get_fresh_filtered_lists(db_path)
    if act == "delete":
        msg = f"Permanently removed '{old_v}' ({affected_courses} courses, {affected_master} master entries updated)"
    elif act == "merge":
        msg = f"Merged '{old_v}' → '{new_v}' ({affected_courses} courses, {affected_master} master entries synced)"
    else:
        msg = f"Renamed '{old_v}' → '{new_v}' ({affected_courses} courses, {affected_master} master entries synced)"

    return {
        "ok": True,
        "message": msg,
        "affected_courses": affected_courses,
        "affected_master": affected_master,
        "lists": fresh_lists,
    }

# === STM_SMART_LISTS_ACL_HELPER ===
def can_access_smart_lists(sess) -> bool:
    if not sess:
        return False
    for k in ("role", "user_role", "department", "dept", "user", "username"):
        if str(sess.get(k) or "").strip():
            return True
    return bool(sess.get("logged_in"))

# STM_1TO1_LECTURER_CODE_GUARD
try:
    _orig_set_lecturer_code_in_db = set_lecturer_code_in_db
except NameError:
    _orig_set_lecturer_code_in_db = None

def set_lecturer_code_in_db(db_path: str, lecturer_name: str, new_code: str):
    import sqlite3 as _sq
    _nm = re.sub(r"\s+", " ", (lecturer_name or "").strip())
    _nm = re.sub(r"\s*\([A-Za-z0-9]{1,12}\)\s*$", "", _nm).strip()
    _cd = re.sub(r"\s+", "", (new_code or "").strip()).upper()
    if not _nm:
        return {"ok": False, "error": "Lecturer name is required."}
    if not db_path or not os.path.exists(db_path):
        return {"ok": False, "error": "Database not found."}

    _c = _stm_open_db(db_path, immediate=True)
    try:
        if _cd:
            owner = _c.execute(
                "SELECT name FROM lecturers WHERE UPPER(COALESCE(code,'')) = ? AND LOWER(TRIM(name)) != LOWER(?)",
                (_cd, _nm),
            ).fetchone()
            if owner:
                return {
                    "ok": False,
                    "error": f"Code '{_cd}' is already assigned to {owner[0]}. Each lecturer must have a unique 1-to-1 code.",
                }
        cur = _c.execute("UPDATE lecturers SET code = ? WHERE LOWER(TRIM(name)) = LOWER(?)", (_cd, _nm))
        if cur.rowcount == 0:
            _c.execute("INSERT INTO lecturers (name, code) VALUES (?, ?)", (_nm, _cd))
        _c.execute(
            "UPDATE courses SET instructor_code = ? WHERE LOWER(TRIM(instructor)) = LOWER(?)",
            (_cd, _nm),
        )
        if _cd:
            bl = _stm_load_deleted_blocklist(_c)
            bl["lecturer_codes"] = [x for x in bl.get("lecturer_codes", []) if x.upper() != _cd]
            _stm_save_deleted_blocklist(_c, bl)
        _c.commit()
    finally:
        _c.close()

    if _orig_set_lecturer_code_in_db:
        try:
            _orig_set_lecturer_code_in_db(db_path, _nm, _cd)
        except Exception:
            pass
    return {"ok": True, "lecturer": _nm, "lecturer_code": _cd, "lists": get_fresh_filtered_lists(db_path)}

def save_lecturer_and_code_in_db(db_path: str, old_name: str, new_name: str, new_code: str = ""):
    import time as _time
    import sqlite3 as _sq
    last_err = None
    for _attempt in range(12):
        try:
            return _save_lecturer_and_code_in_db_impl(db_path, old_name, new_name, new_code)
        except _sq.OperationalError as _oe:
            last_err = _oe
            if "locked" in str(_oe).lower() or "busy" in str(_oe).lower():
                _time.sleep(0.25 * (_attempt + 1))
                continue
            return {"ok": False, "error": f"Database error: {_oe}"}
        except Exception as _ex:
            return {"ok": False, "error": str(_ex)}
    return {"ok": False, "error": f"Database busy, please try again ({last_err})"}

def _save_lecturer_and_code_in_db_impl(db_path: str, old_name: str, new_name: str, new_code: str = ""):
    import sqlite3 as _sq
    _old = re.sub(r"\s+", " ", (old_name or "").strip())
    _old = re.sub(r"\s*\([A-Za-z0-9]{1,12}\)\s*$", "", _old).strip()
    _new = re.sub(r"\s+", " ", (new_name or "").strip())
    _new = re.sub(r"\s*\([A-Za-z0-9]{1,12}\)\s*$", "", _new).strip()
    _cd = re.sub(r"\s+", "", (new_code or "").strip()).upper()

    if not _new:
        return {"ok": False, "error": "Lecturer name cannot be empty."}
    if not _old:
        _old = _new
    if not db_path or not os.path.exists(db_path):
        return {"ok": False, "error": "Database not found."}

    _c = _stm_open_db(db_path, immediate=True)
    _c.row_factory = _sq.Row
    try:
        # 1. Check 1-to-1 code uniqueness against any other lecturer
        if _cd:
            owner = _c.execute(
                "SELECT name FROM lecturers WHERE UPPER(COALESCE(code,'')) = ? AND LOWER(TRIM(name)) NOT IN (LOWER(?), LOWER(?))",
                (_cd, _old, _new),
            ).fetchone()
            if owner:
                return {
                    "ok": False,
                    "error": f"Code '{_cd}' is already assigned to {owner[0]}. Each lecturer must have a unique 1-to-1 code.",
                }

        # 2. Update/merge in lecturers table
        old_rows = _c.execute(
            "SELECT id, name, COALESCE(code,'') AS code FROM lecturers WHERE LOWER(TRIM(name)) = LOWER(?)",
            (_old,),
        ).fetchall()
        new_rows = _c.execute(
            "SELECT id, name, COALESCE(code,'') AS code FROM lecturers WHERE LOWER(TRIM(name)) = LOWER(?)",
            (_new,),
        ).fetchall()

        if _old.lower() != _new.lower() and new_rows:
            keep_id = new_rows[0]["id"]
            _c.execute("UPDATE lecturers SET name = ?, code = ? WHERE id = ?", (_new, _cd, keep_id))
            for r in old_rows:
                _c.execute("DELETE FROM lecturers WHERE id = ?", (r["id"],))
            for r in new_rows[1:]:
                _c.execute("DELETE FROM lecturers WHERE id = ?", (r["id"],))
        elif old_rows:
            keep_id = old_rows[0]["id"]
            _c.execute("UPDATE lecturers SET name = ?, code = ? WHERE id = ?", (_new, _cd, keep_id))
            for r in old_rows[1:]:
                _c.execute("DELETE FROM lecturers WHERE id = ?", (r["id"],))
        else:
            _c.execute("INSERT INTO lecturers (name, code) VALUES (?, ?)", (_new, _cd))

        # 3. Cascade rename & code sync in courses table
        for cr in _c.execute("SELECT id, COALESCE(instructor,'') AS inst, COALESCE(instructor_code,'') AS icd FROM courses").fetchall():
            inst_s = cr["inst"].strip()
            if not inst_s:
                continue
            parts = [p.strip() for p in re.split(r"\s*[,;/]\s*", inst_s) if p.strip()]
            changed = False
            next_parts = []
            seen_p = set()
            for p in parts:
                if p.lower() == _old.lower():
                    p = _new
                    changed = True
                if p.lower() not in seen_p:
                    seen_p.add(p.lower())
                    next_parts.append(p)
            if changed:
                next_inst = ", ".join(next_parts)
                if len(next_parts) == 1:
                    _c.execute("UPDATE courses SET instructor = ?, instructor_code = ? WHERE id = ?", (next_inst, _cd, cr["id"]))
                else:
                    _c.execute("UPDATE courses SET instructor = ? WHERE id = ?", (next_inst, cr["id"]))
            elif len(parts) == 1 and parts[0].lower() == _new.lower():
                _c.execute("UPDATE courses SET instructor_code = ? WHERE id = ?", (_cd, cr["id"]))

        # 4. Update deleted blocklist (unblock new name/code, block old renamed name)
        bl = _stm_load_deleted_blocklist(_c)
        bl["lecturers"] = [x for x in bl.get("lecturers", []) if not _stm_same_person(x, _new)]
        if _old.lower() != _new.lower() and not any(_stm_same_person(x, _old) for x in bl["lecturers"]):
            bl["lecturers"].append(_old)
        if _cd:
            bl["lecturer_codes"] = [x for x in bl.get("lecturer_codes", []) if x.upper() != _cd]
        _stm_save_deleted_blocklist(_c, bl)

        _c.commit()
    finally:
        _c.close()

    return {
        "ok": True,
        "message": f"Saved {_new}" + (f" ({_cd})" if _cd else ""),
        "lists": get_fresh_filtered_lists(db_path),
    }

