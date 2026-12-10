import csv, io, re, sqlite3
from datetime import datetime

DEPT_ORDER = ["registry", "tee_en", "tee_zh", "tee_ms", "tee_ta", "postgrad"]
DEPT_ALIAS = {
    "academic office": "registry", "in campus": "registry",
    "tee - english": "tee_en", "tee — english": "tee_en",
    "tee - chinese": "tee_zh", "tee — chinese": "tee_zh",
    "tee - bahasa melayu": "tee_ms", "tee — bahasa melayu": "tee_ms",
    "tee - tamil": "tee_ta", "tee — tamil": "tee_ta",
    "postgraduate office": "postgrad", "graduate school": "postgrad",
}

def get_dept_progress(db_path, dept_labels, year_filter=""):
    c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
    sql = "SELECT department, syllabus_stored_name FROM courses WHERE COALESCE(deleted_at,'')='' AND department!='library'"
    params = []
    if year_filter: sql += " AND CAST(year AS TEXT)=?"; params.append(str(year_filter))
    rows = c.execute(sql, params).fetchall(); c.close()
    stats = {d: {"code": d, "label": dept_labels.get(d, d), "total": 0, "uploaded": 0} for d in DEPT_ORDER}
    for r in rows:
        d = r["department"]
        if d not in stats: stats[d] = {"code": d, "label": dept_labels.get(d, d), "total": 0, "uploaded": 0}
        stats[d]["total"] += 1
        if (r["syllabus_stored_name"] or "").strip(): stats[d]["uploaded"] += 1
    out = []
    for item in stats.values():
        if item["total"] > 0:
            item["missing"] = item["total"] - item["uploaded"]
            item["pct"] = round(item["uploaded"] * 100 / item["total"])
            out.append(item)
    return out

def build_missing_text(db_path, dept_labels, dept="", year="", prog=""):
    c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
    sql = "SELECT * FROM courses WHERE COALESCE(deleted_at,'')='' AND department!='library' AND TRIM(COALESCE(syllabus_stored_name,''))=''"
    params = []
    if dept: sql += " AND department=?"; params.append(dept)
    if year: sql += " AND CAST(year AS TEXT)=?"; params.append(str(year))
    rows = c.execute(sql + " ORDER BY year DESC, semester ASC, course_code ASC, course_title ASC", params).fetchall(); c.close()
    if prog:
        rows = [r for r in rows if prog in [x.strip() for x in re.split(r'\s*(?:/|,)\s*', r["programme"] or "") if x.strip()]]
    if not rows: return "All matching courses have uploaded their Course Outlines."
    lines = [f"STM Course Outline — Missing List ({len(rows)} course(s))", "=" * 48]
    for d in DEPT_ORDER + sorted({r["department"] for r in rows if r["department"] not in DEPT_ORDER}):
        d_rows = [r for r in rows if r["department"] == d]
        if not d_rows: continue
        lines.append(f"\n[{dept_labels.get(d, d)}] ({len(d_rows)} missing)")
        for r in d_rows:
            code = f"{r['course_code']} " if (r['course_code'] or '').strip() else ""
            inst = f" — {r['instructor']}" if (r['instructor'] or '').strip() else ""
            lines.append(f"  - ({r['year']} | {r['semester']}) {code}{r['course_title']} [{r['programme']}]{inst}")
    return "\n".join(lines)

def import_courses_csv(db_path, csv_text, valid_depts):
    reader = csv.DictReader(io.StringIO((csv_text or "").lstrip("\ufeff")))
    c = sqlite3.connect(db_path); now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    added = skipped = 0; errors = []
    for idx, row in enumerate(reader, start=2):
        norm = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        raw_d = norm.get("department", "")
        dept = raw_d if raw_d in valid_depts else DEPT_ALIAS.get(raw_d.lower(), "")
        title = norm.get("course_title", "")
        yr_s = norm.get("year", "")
        sem = norm.get("semester", "")
        prog = "/".join([p.strip() for p in re.split(r'\s*(?:/|,)\s*', norm.get("programme", "")) if p.strip()])
        if not (dept and title and yr_s.isdigit() and sem and prog):
            errors.append(f"Row {idx}: missing or invalid department/programme/year/semester/course_title"); continue
        code, ctype, inst, icode, notes = norm.get("course_code",""), norm.get("course_type",""), norm.get("instructor",""), norm.get("instructor_code",""), norm.get("textbook_notes","")
        dup = c.execute("SELECT 1 FROM courses WHERE COALESCE(deleted_at,'')='' AND department=? AND year=? AND semester=? AND course_code=? AND course_title=?", (dept, int(yr_s), sem, code, title)).fetchone()
        if dup: skipped += 1; continue
        c.execute("INSERT INTO courses (department,programme,year,semester,course_code,course_title,course_type,instructor,instructor_code,textbook_notes,syllabus_filename,syllabus_stored_name,prep_status,library_note,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,'','','Pending','',?)", (dept, prog, int(yr_s), sem, code, title, ctype, inst, icode, notes, now))
        for p_one in prog.split("/"):
            if p_one: c.execute("INSERT OR IGNORE INTO programmes (name) VALUES (?)", (p_one,))
        for l_one in [x.strip() for x in re.split(r'\s*(?:/|&|,)\s*', inst) if x.strip()]:
            c.execute("INSERT OR IGNORE INTO lecturers (name) VALUES (?)", (l_one,))
        added += 1
    c.commit(); c.close(); return added, skipped, errors

def build_catalog_csv(db_path, dept_labels, q="", inst_q="", dept="", yr="", prog="", status=""):
    c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
    sql = "SELECT * FROM courses WHERE COALESCE(deleted_at,'')='' AND department!='library'"
    params = []
    if dept: sql += " AND department=?"; params.append(dept)
    if yr: sql += " AND CAST(year AS TEXT)=?"; params.append(str(yr))
    if q:
        like = f"%{q}%"
        sql += " AND (LOWER(COALESCE(course_code,'')) LIKE LOWER(?) OR LOWER(COALESCE(course_title,'')) LIKE LOWER(?))"
        params.extend([like, like])
    if inst_q:
        sql += " AND LOWER(COALESCE(instructor,'')) LIKE LOWER(?)"; params.append(f"%{inst_q}%")
    rows = c.execute(sql + " ORDER BY year DESC, department ASC, semester ASC, course_code ASC, course_title ASC", params).fetchall(); c.close()
    if prog:
        rows = [r for r in rows if prog in [x.strip() for x in re.split(r'\s*(?:/|,)\s*', r["programme"] or "") if x.strip()]]
    if status == "uploaded":
        rows = [r for r in rows if (r["syllabus_stored_name"] or "").strip()]
    elif status == "missing":
        rows = [r for r in rows if not (r["syllabus_stored_name"] or "").strip()]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Department", "Year", "Semester", "Programme", "Course Code", "Course Title", "Category", "Lecturer", "Lecturer Code", "Textbook / Course Notes", "Outline Status", "Outline Filename"])
    for r in rows:
        has_file = bool((r["syllabus_stored_name"] or "").strip())
        w.writerow([dept_labels.get(r["department"], r["department"]), r["year"], r["semester"], r["programme"], r["course_code"], r["course_title"], r["course_type"], r["instructor"], r["instructor_code"], r["textbook_notes"], "Uploaded" if has_file else "Not uploaded", r["syllabus_filename"] if has_file else ""])
    return "\ufeff" + buf.getvalue()

def get_lecturer_workload(db_path, dept_labels, year_filter=""):
    c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
    sql = "SELECT department, year, semester, course_code, course_title, programme, instructor FROM courses WHERE COALESCE(deleted_at,'')='' AND department!='library' AND TRIM(COALESCE(instructor,''))!=''"
    params = []
    if year_filter: sql += " AND CAST(year AS TEXT)=?"; params.append(str(year_filter))
    rows = c.execute(sql + " ORDER BY year DESC, semester ASC, course_code ASC", params).fetchall(); c.close()
    agg = {}
    for r in rows:
        depts_label = "In Campus" if r["department"] == "registry" else dept_labels.get(r["department"], r["department"])
        label = f"{r['semester']}: {r['course_code']} {r['course_title']}".strip() + f" [{depts_label}]"
        for name in [x.strip() for x in re.split(r'\s*(?:/|&|,)\s*', r["instructor"] or "") if x.strip()]:
            item = agg.setdefault(name, {"name": name, "count": 0, "depts": set(), "courses": []})
            item["count"] += 1
            item["depts"].add(depts_label)
            item["courses"].append(label)
    out = [{"name": v["name"], "count": v["count"], "depts": sorted(v["depts"]), "courses": v["courses"]} for v in agg.values()]
    return sorted(out, key=lambda x: (-x["count"], x["name"].lower()))

def init_library_feedback_db(db_path):
    c = sqlite3.connect(db_path)
    try: c.execute("ALTER TABLE courses ADD COLUMN koha_url TEXT DEFAULT ''")
    except Exception: pass
    c.commit(); c.close()
