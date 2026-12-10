import re, sqlite3
from datetime import datetime

def merge_lecturers(db_path, src_name, dst_name):
    s, d = (src_name or "").strip(), (dst_name or "").strip()
    if not s or not d or s == d: return 0
    c = sqlite3.connect(db_path); updated = 0
    for cid, raw in c.execute("SELECT id, instructor FROM courses WHERE instructor LIKE ?", (f"%{s}%",)).fetchall():
        parts = [p.strip() for p in re.split(r'\s*(?:/|&|,)\s*', raw or "") if p.strip()]
        new_parts = list(dict.fromkeys([d if p == s else p for p in parts]))
        new_val = " / ".join(new_parts)
        if new_val != raw:
            c.execute("UPDATE courses SET instructor=? WHERE id=?", (new_val, cid)); updated += 1
    c.execute("INSERT OR IGNORE INTO lecturers (name) VALUES (?)", (d,))
    c.execute("DELETE FROM lecturers WHERE name=?", (s,))
    c.commit(); c.close(); return updated

def rollover_courses(db_path, dept, from_yr, to_yr, sem=""):
    c = sqlite3.connect(db_path); c.row_factory = sqlite3.Row
    sql = "SELECT * FROM courses WHERE COALESCE(deleted_at,'')='' AND year=?"
    params = [int(from_yr)]
    if dept and dept != "ALL": sql += " AND department=?"; params.append(dept)
    if sem and sem != "ALL": sql += " AND semester=?"; params.append(sem)
    rows = c.execute(sql, params).fetchall()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S"); added = 0
    for r in rows:
        dup = c.execute("SELECT 1 FROM courses WHERE department=? AND year=? AND semester=? AND course_code=? AND course_title=?",
                        (r["department"], int(to_yr), r["semester"], r["course_code"], r["course_title"])).fetchone()
        if dup: continue
        c.execute("INSERT INTO courses (department,programme,year,semester,course_code,course_title,course_type,instructor,instructor_code,textbook_notes,syllabus_filename,syllabus_stored_name,prep_status,library_note,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,'','','Pending','',?)",
                  (r["department"], r["programme"], int(to_yr), r["semester"], r["course_code"], r["course_title"], r["course_type"], r["instructor"], r["instructor_code"], r["textbook_notes"], now))
        added += 1
    c.commit(); c.close(); return added
