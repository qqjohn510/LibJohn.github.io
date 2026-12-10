from site_config import get_site_config as _get_site_cfg
"""後台課程管理、批次上傳與 Superadmin 管理路由模組。"""


def register_manage_routes(app, core):
    DB_PATH = core.DB_PATH
    DEPT_LABELS = core.DEPT_LABELS
    DIGEST_DELAY_SECONDS = core.DIGEST_DELAY_SECONDS
    MANAGE_INNER = core.MANAGE_INNER
    PREP_STATUSES = core.PREP_STATUSES
    PUBLIC_BASE_URL = core.PUBLIC_BASE_URL
    Path = core.Path
    UPLOAD_DIR = core.UPLOAD_DIR
    _auto_bib_cache_path = core._auto_bib_cache_path
    _get_shared_files = core._get_shared_files
    _ingest_one_syllabus_file = core._ingest_one_syllabus_file
    _read_auto_bib_queue_unlocked = core._read_auto_bib_queue_unlocked
    _safe_unlink = core._safe_unlink
    _schedule_auto_bib_delayed = core._schedule_auto_bib_delayed
    _send_email_now = core._send_email_now
    _sync_shared_syllabus = core._sync_shared_syllabus
    _with_auto_bib_queue_flock = core._with_auto_bib_queue_flock
    _write_auto_bib_queue_unlocked = core._write_auto_bib_queue_unlocked
    abort = core.abort
    add_category = core.add_category
    add_lecturer = core.add_lecturer
    add_programme = core.add_programme
    build_3tier_groups = core.build_3tier_groups
    can_manage_course = core.can_manage_course
    change_own_password = core.change_own_password
    current_lang = core.current_lang
    current_role = core.current_role
    datetime = core.datetime
    delete_category = core.delete_category
    delete_lecturer = core.delete_lecturer
    delete_programme = core.delete_programme
    delete_user = core.delete_user
    expand_zh_variants = core.expand_zh_variants
    flash = core.flash
    get_db = core.get_db
    get_known_instructors = core.get_known_instructors
    get_status_map = core.get_status_map
    json = core.json
    jsonify = core.jsonify
    list_programmes = core.list_programmes
    log_audit = core.log_audit
    merge_lecturers = core.merge_lecturers
    purge_course = core.purge_course
    queue_library_notice = core.queue_library_notice
    re = core.re
    redirect = core.redirect
    render_page = core.render_page
    request = core.request
    require_any_login = core.require_any_login
    require_library = core.require_library
    restore_course = core.restore_course
    rollover_courses = core.rollover_courses
    save_syllabus_file = core.save_syllabus_file
    session = core.session
    upsert_user = core.upsert_user
    url_for = core.url_for
    uuid = core.uuid

    def _find_course_duplicates(course_code: str, course_title: str = ""):
        import re as _re
        _raw_code = (course_code or "").strip()
        if _re.fullmatch(r"(?i)n/?a|none|null|-+", _raw_code):
            _raw_code = ""
        norm_code = _re.sub(r"[\s\-]+", "", _raw_code).upper()
        raw_title = (course_title or "").strip()

        _T2S_MAP = str.maketrans({
            "靈":"灵","動":"动","學":"学","導":"导","輔":"辅","聖":"圣","經":"经","舊":"旧",
            "約":"约","會":"会","歷":"历","釋":"释","講":"讲","統":"统","倫":"伦","門":"门",
            "佈":"布","護":"护","羅":"罗","馬":"马","書":"书","啟":"启","錄":"录","詩":"诗",
            "創":"创","記":"记","實":"实","踐":"践","領":"领","裝":"装","備":"备","運":"运",
            "課":"课","綱":"纲","語":"语","論":"论","傳":"传","師":"师","養":"养","禱":"祷",
            "讚":"赞","義":"义","禮":"礼","儀":"仪","國":"国","際":"际","亞":"亚","華":"华",
            "漢":"汉","粵":"粤","體":"体","驗":"验","證":"证","據":"据","諮":"咨","詢":"询",
            "協":"协","談":"谈","醫":"医","關":"关","顧":"顾","懷":"怀","傷":"伤","親":"亲",
            "兒":"儿","樂":"乐","齡":"龄","財":"财","務":"务","溝":"沟","衝":"冲","處":"处",
            "調":"调","復":"复","興":"兴","辯":"辩","譯":"译","註":"注","簡":"简","專":"专",
            "題":"题","讀":"读","寫":"写","進":"进","階":"阶","級":"级","礎":"础","習":"习",
            "與":"与","為":"为","從":"从","對":"对","開":"开","發":"发","現":"现","當":"当",
            "東":"东","來":"来","衛":"卫","長":"长","賜":"赐","愛":"爱","獻":"献","贖":"赎",
            "審":"审","預":"预","異":"异","區":"区","職":"职","機":"机","臘":"腊","詞":"词",
            "彙":"汇","冊":"册","選":"选","討":"讨","報":"报","應":"应","則":"则","問":"问",
            "戰":"战","練":"练","見":"见","係":"系","繫":"系","聯":"联","絡":"络","網":"网",
            "數":"数","碼":"码","資":"资","訊":"讯","時":"时","間":"间","節":"节","慶":"庆",
            "團":"团","組":"组","帶":"带","訓":"训","總":"总","結":"结","綜":"综","覽":"览",
            "鳥":"鸟","視":"视","萬":"万","億":"亿","個":"个","們":"们","這":"这","裡":"里",
            "裏":"里","麼":"么","無":"无","點":"点","線":"线","層":"层","類":"类","別":"别",
            "種":"种","樣":"样","條":"条","標":"标","準":"准","規":"规","範":"范","織":"织",
            "構":"构","計":"计","劃":"划","評":"评","檢":"检","歸":"归","賽":"赛","彌":"弥",
            "鴻":"鸿","該":"该","瑪":"玛","猶":"犹","翰":"翰",
        })
        def _norm_title(s: str) -> str:
            s = (s or "").translate(_T2S_MAP).lower()
            return _re.sub(r"[^\w\u4e00-\u9fff]+", "", s).replace("_", "")

        nt = _norm_title(raw_title)
        cjk_len = sum(1 for ch in nt if "\u4e00" <= ch <= "\u9fff")
        title_ready = (cjk_len >= 2) or (len(nt) >= 3)
        if not norm_code and not title_ready:
            return []

        conn = get_db()
        try:
            all_rows = conn.execute(
                "SELECT id, department, programme, year, semester, course_code, course_title, instructor, syllabus_filename "
                "FROM courses WHERE COALESCE(deleted_at,'')='' ORDER BY year DESC, id DESC"
            ).fetchall()
            scored = []
            for r in all_rows:
                d = dict(r)
                r_code = _re.sub(r"[\s\-]+", "", (d.get("course_code") or "").strip()).upper()
                if _re.fullmatch(r"(?i)n/?a|none|null", r_code):
                    r_code = ""
                r_nt = _norm_title(d.get("course_title") or "")
                score = 0
                if norm_code and r_code and norm_code == r_code:
                    score = max(score, 100)
                if title_ready and r_nt:
                    if nt == r_nt:
                        score = max(score, 95)
                    elif nt in r_nt:
                        score = max(score, 80)
                    elif ((sum(1 for ch in r_nt if "\u4e00" <= ch <= "\u9fff") >= 2) or len(r_nt) >= 4) and (r_nt in nt):
                        score = max(score, 75)
                if score > 0:
                    scored.append((score, int(d.get("year") or 0), int(d.get("id") or 0), d))
            scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
            return [x[3] for x in scored[:8]]
        finally:
            conn.close()


    @app.route("/api/smart-lists/save-course-pair", methods=["POST"])
    @require_any_login
    def api_smart_lists_save_course_pair():
        import smart_lists as _sl_acl
        if not _sl_acl.can_access_smart_lists(session):
            return jsonify({'ok': False, 'error': 'Permission denied (Library / Academic Office only).'}), 403
        import smart_lists
        data = request.get_json(silent=True) or request.form or {}
        old_title = (data.get("old_title") or "").strip()
        new_title = (data.get("new_title") or "").strip()
        old_code = (data.get("old_code") or "").strip()
        new_code = (data.get("new_code") or "").strip()
        db_p = globals().get("DB_PATH") or "/app/data/syllabus.db"
        if not Path(str(db_p)).exists() and Path("syllabus.db").exists():
            db_p = "syllabus.db"
        res = smart_lists.save_course_title_and_code_in_db(str(db_p), old_title, new_title, old_code, new_code)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.route("/api/smart-lists/save-lecturer-pair", methods=["POST"])
    @require_any_login
    def api_smart_lists_save_lecturer_pair():
        import smart_lists as _sl_acl
        if not _sl_acl.can_access_smart_lists(session):
            return jsonify({'ok': False, 'error': 'Permission denied (Library / Academic Office only).'}), 403
        import smart_lists
        data = request.get_json(silent=True) or request.form or {}
        old_name = (data.get("old_name") or "").strip()
        new_name = (data.get("new_name") or "").strip()
        new_code = (data.get("new_code") or "").strip()
        db_p = globals().get("DB_PATH") or "/app/data/syllabus.db"
        if not Path(str(db_p)).exists() and Path("syllabus.db").exists():
            db_p = "syllabus.db"
        res = smart_lists.save_lecturer_and_code_in_db(str(db_p), old_name, new_name, new_code)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.route("/api/smart-lists/set-lecturer-code", methods=["POST"])
    @require_any_login
    def api_smart_lists_set_lecturer_code():
        import smart_lists as _sl_acl
        if not _sl_acl.can_access_smart_lists(session):
            return jsonify({'ok': False, 'error': 'Permission denied (Library / Academic Office only).'}), 403
        import smart_lists
        data = request.get_json(silent=True) or request.form or {}
        lecturer = (data.get("lecturer") or data.get("name") or "").strip()
        code = (data.get("lecturer_code") or data.get("code") or "").strip()
        db_p = globals().get("DB_PATH") or "/app/data/syllabus.db"
        if not Path(str(db_p)).exists() and Path("syllabus.db").exists():
            db_p = "syllabus.db"
        res = smart_lists.set_lecturer_code_in_db(str(db_p), lecturer, code)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.route("/api/smart-lists/update-course-field", methods=["POST"])
    @require_any_login
    def api_smart_lists_update_course_field():
        import smart_lists as _sl_acl
        if not _sl_acl.can_access_smart_lists(session):
            return jsonify({'ok': False, 'error': 'Permission denied (Library / Academic Office only).'}), 403
        import smart_lists
        data = request.get_json(silent=True) or request.form or {}
        field = (data.get("field") or "").strip()
        old_val = (data.get("old_value") or "").strip()
        new_val = (data.get("new_value") or "").strip()
        db_p = globals().get("DB_PATH") or "/app/data/syllabus.db"
        if not Path(str(db_p)).exists() and Path("syllabus.db").exists():
            db_p = "syllabus.db"
        res = smart_lists.update_course_field_in_db(str(db_p), field, old_val, new_val)
        return jsonify(res), (200 if res.get("ok") else 400)

    @app.route("/api/manage/course-catalog", methods=["GET"])
    @require_any_login
    def api_manage_course_catalog():
        import re as _re
        import app as _app
        _T2S = str.maketrans({
            "靈":"灵","動":"动","學":"学","導":"导","輔":"辅","聖":"圣","經":"经","舊":"旧",
            "約":"约","會":"会","歷":"历","釋":"释","講":"讲","統":"统","倫":"伦","門":"门",
            "佈":"布","護":"护","羅":"罗","馬":"马","書":"书","啟":"启","錄":"录","詩":"诗",
            "創":"创","記":"记","實":"实","踐":"践","領":"领","裝":"装","備":"备","運":"运",
            "課":"课","綱":"纲","語":"语","論":"论","傳":"传","師":"师","養":"养","禱":"祷",
            "讚":"赞","義":"义","禮":"礼","儀":"仪","國":"国","際":"际","亞":"亚","華":"华",
            "漢":"汉","粵":"粤","體":"体","驗":"验","證":"证","據":"据","諮":"咨","詢":"询",
            "協":"协","談":"谈","醫":"医","關":"关","顧":"顾","懷":"怀","傷":"伤","親":"亲",
            "兒":"儿","樂":"乐","齡":"龄","財":"财","務":"务","溝":"沟","衝":"冲","處":"处",
            "調":"调","復":"复","興":"兴","辯":"辩","譯":"译","註":"注","簡":"简","專":"专",
            "題":"题","讀":"读","寫":"写","進":"进","階":"阶","級":"级","礎":"础","習":"习",
            "與":"与","為":"为","從":"从","對":"对","開":"开","發":"发","現":"现","當":"当",
            "東":"东","來":"来","衛":"卫","長":"长","賜":"赐","愛":"爱","獻":"献","贖":"赎",
            "審":"审","預":"预","異":"异","區":"区","職":"职","機":"机","臘":"腊","詞":"词",
            "彙":"汇","冊":"册","選":"选","討":"讨","報":"报","應":"应","則":"则","問":"问",
            "戰":"战","練":"练","見":"见","係":"系","繫":"系","聯":"联","絡":"络","網":"网",
            "數":"数","碼":"码","資":"资","訊":"讯","時":"时","間":"间","節":"节","慶":"庆",
            "團":"团","組":"组","帶":"带","訓":"训","總":"总","結":"结","綜":"综","覽":"览",
            "鳥":"鸟","視":"视","萬":"万","億":"亿","個":"个","們":"们","這":"这","裡":"里",
            "裏":"里","麼":"么","無":"无","點":"点","線":"线","層":"层","類":"类","別":"别",
            "種":"种","樣":"样","條":"条","標":"标","準":"准","規":"规","範":"范","織":"织",
            "構":"构","計":"计","劃":"划","評":"评","檢":"检","歸":"归","賽":"赛","彌":"弥",
            "鴻":"鸿","該":"该","瑪":"玛","猶":"犹","翰":"翰"
        })
        def _norm(s: str) -> str:
            s = (s or "").translate(_T2S).lower()
            return _re.sub(r"[\s\-_:,.;/\\()\[\]{}\"\'`~!?（）【】「」『』：，。；、·—–]+", "", s)
        conn = _app.get_db()
        try:
            rows = conn.execute(
                "SELECT id, department, course_type, year, semester, course_code, course_title, instructor, instructor_code "
                "FROM courses WHERE COALESCE(deleted_at,'')='' AND TRIM(COALESCE(course_title,''))!='' "
                "ORDER BY year DESC, id DESC"
            ).fetchall()
            buckets = {}
            for r in rows:
                raw_title = _re.sub(r"\s+", " ", (r["course_title"] or "").strip())
                if not raw_title:
                    continue
                raw_code = (r["course_code"] or "").strip()
                if _re.fullmatch(r"(?i)n/?a|none|null|-+", raw_code):
                    raw_code = ""
                norm_code = _re.sub(r"[\s\-]+", "", raw_code).upper()
                norm_t = _norm(raw_title)
                if not norm_t:
                    continue
                key = (norm_code, norm_t)
                yr = int(r["year"] or 0)
                cat = (r["course_type"] or "").strip()
                inst = (r["instructor"] or "").strip()
                icode = (r["instructor_code"] or "").strip()
                if key not in buckets:
                    buckets[key] = {
                        "course_code": raw_code,
                        "course_title": raw_title,
                        "norm_code": norm_code,
                        "norm_title": norm_t,
                        "department": (r["department"] or "").strip(),
                        "category": cat,
                        "course_type": cat,
                        "instructor": inst,
                        "instructor_code": icode,
                        "count": 1,
                        "latest_year": yr,
                    }
                else:
                    b = buckets[key]
                    b["count"] += 1
                    if not b["course_code"] and raw_code:
                        b["course_code"] = raw_code
                    if not b["category"] and cat:
                        b["category"] = cat
                        b["course_type"] = cat
                    if not b["instructor"] and inst:
                        b["instructor"] = inst
                    if not b["instructor_code"] and icode:
                        b["instructor_code"] = icode
            items = sorted(
                buckets.values(),
                key=lambda x: (-x["count"], -x["latest_year"], x["course_code"], x["course_title"].lower()),
            )
            return jsonify({"ok": True, "catalog": items})
        finally:
            conn.close()

    @app.route("/api/manage/parse-outline-meta", methods=["POST"])
    @require_any_login
    def api_manage_parse_outline_meta():
        import outline_meta
        f = request.files.get("file")
        if not f or not (f.filename or "").strip():
            return jsonify({"ok": False, "error": "No file uploaded"}), 400
        res = outline_meta.extract_outline_metadata(f.filename, f.read() or b"")
        dups = _find_course_duplicates(res.get("course_code", ""), res.get("course_title", ""))
        res["duplicates"] = dups
        res["existing_match"] = dups[0] if dups else None
        return jsonify(res)

    @app.route("/api/manage/check-duplicate", methods=["GET", "POST"])
    @require_any_login
    def api_manage_check_duplicate():
        data = request.get_json(silent=True) or request.form or request.args
        code = (data.get("course_code") or "").strip()
        title = (data.get("course_title") or "").strip()
        dups = _find_course_duplicates(code, title)
        return jsonify({"ok": True, "duplicates": dups, "existing_match": dups[0] if dups else None})

    @app.route("/manage/lib-feedback/<int:cid>", methods=["POST"])
    @require_any_login
    def manage_lib_feedback(cid):
        if current_role() != "library" and session.get("role") != "library" and session.get("user_role") not in ("superadmin", "admin"):
            flash("Permission denied.", "error")
            return redirect(url_for("manage"))
        st = request.form.get("prep_status") if request.form.get("prep_status") in ("Pending", "Checking", "Ready") else "Pending"
        url = (request.form.get("koha_url") or "").strip()
        if url and not url.startswith(("http://", "https://")):
            url = "https://" + url
        note = (request.form.get("library_note") or "").strip()
        c = get_db()
        r = c.execute("SELECT course_code, course_title FROM courses WHERE id=?", (cid,)).fetchone()
        c.execute("UPDATE courses SET prep_status=?, koha_url=?, library_note=? WHERE id=?", (st, url, note, cid))
        c.commit()
        c.close()
        if r:
            log_audit(DB_PATH, session.get("username") or current_role() or "library", current_role(), "LIB_FEEDBACK", f"{r['course_code']} {r['course_title']}".strip(), f"status={st}")
        flash("Updated library reserve / Koha feedback.", "ok")
        return redirect(url_for("manage"))

    @app.route("/manage")
    @require_any_login
    def manage():
        edit_id = request.args.get("edit_id", type=int)
        conn = get_db()
        edit_row = None
        if edit_id:
            row = conn.execute("SELECT * FROM courses WHERE id = ?", (edit_id,)).fetchone()
            if row and can_manage_course(row):
                edit_row = row
            else:
                flash("您沒有權限編輯此筆科目。", "error")
        db_progs = [
            p.strip()
            for row in conn.execute("SELECT DISTINCT programme FROM courses WHERE TRIM(programme) != ''").fetchall()
            for p in row["programme"].replace("/", ",").split(",") if p.strip()
        ]
        all_programmes = list(dict.fromkeys(list_programmes(DB_PATH) + db_progs))
        known_instructors = get_known_instructors(conn)
        q_kw = (request.args.get("q") or "").strip()
        q_course = (request.args.get("q_course") or "").strip()
        q_lecturer = (request.args.get("q_lecturer") or "").strip()
        q_dept = (request.args.get("dept") or "").strip()
        q_yr = (request.args.get("year") or "").strip()
        q_status = (request.args.get("status") or "").strip()
        q_prog = (request.args.get("programme") or "").strip()
        q_sem = (request.args.get("semester") or "").strip()
        all_rows = conn.execute(
            "SELECT * FROM courses WHERE COALESCE(deleted_at,'')='' ORDER BY year DESC, department ASC, semester ASC, course_type ASC, course_code ASC, course_title ASC"
        ).fetchall()
        avail_years = sorted({r["year"] for r in all_rows}, reverse=True)
        courses = []
        for r in all_rows:
            if q_dept and r["department"] != q_dept: continue
            if q_yr and str(r["year"]) != q_yr: continue
            _hf = bool((r["syllabus_stored_name"] or "").strip())
            if q_status == "uploaded" and not _hf: continue
            if q_status == "missing" and _hf: continue
            if q_prog and q_prog.lower() not in (r["programme"] or "").lower(): continue
            if q_sem:
                _sf, _rs = q_sem.lower(), (r["semester"] or "").lower()
                if _sf in ("1st semester","semester 1") and ("1st semester" not in _rs and "semester 1" not in _rs): continue
                elif _sf in ("2nd semester","semester 2") and ("2nd semester" not in _rs and "semester 2" not in _rs): continue
                elif _sf not in ("1st semester","semester 1","2nd semester","semester 2") and _sf not in _rs: continue
            if q_kw:
                hay = f"{r['course_code']} {r['course_title']} {r['instructor_code']} {r['instructor']} {r['programme']} {r['semester']} {r['textbook_notes']}".lower()
                if not any(qv.lower() in hay for qv in core.expand_lecturer_aliases(DB_PATH, q_kw, expand_zh_variants)):
                    continue
            if q_course:
                c_hay = f"{r['course_code']} {r['course_title']}".lower()
                if not any(qv in c_hay for qv in expand_zh_variants(q_course.lower())):
                    continue
            if q_lecturer:
                l_hay = f"{r['instructor_code']} {r['instructor']}".lower()
                if not any(qv.lower() in l_hay for qv in core.expand_lecturer_aliases(DB_PATH, q_lecturer, expand_zh_variants)):
                    continue
            courses.append(r)
        courses.sort(key=lambda r: 0 if (r["syllabus_stored_name"] or "").strip() else 1)
        grouped_manage = build_3tier_groups(courses)
        shared_files = _get_shared_files(conn)
        auto_bib_counts = {}
        auto_bib_dir = Path("/app/data/auto_bib")
        if auto_bib_dir.is_dir():
            for jf in auto_bib_dir.glob("*.json"):
                try:
                    jd = json.loads(jf.read_text(encoding="utf-8"))
                    if isinstance(jd, dict) and jd.get("items") is not None:
                        cnt = len(jd.get("items") or [])
                        auto_bib_counts[jf.stem] = cnt
                        sn_val = str(jd.get("stored_name") or "").strip()
                        if sn_val:
                            auto_bib_counts[sn_val] = cnt
                            auto_bib_counts[Path(sn_val).name] = cnt
                except Exception:
                    pass
        conn.close()
        return render_page(
            "上傳與用書管理",
            MANAGE_INNER,
            auto_bib_counts=auto_bib_counts,
            edit_row=edit_row,
            courses=courses, grouped_manage=grouped_manage, avail_years=avail_years, q_kw=q_kw, q_course=q_course, q_lecturer=q_lecturer, q_dept=q_dept, shared_files=shared_files, q_yr=q_yr, q_status=q_status, q_prog=q_prog, q_sem=q_sem,
            all_programmes=all_programmes,
            known_instructors=known_instructors,
            prep_statuses=PREP_STATUSES,
            status_map=get_status_map(current_lang()),
            current_year=datetime.now().year,
        )

    @app.route("/save", methods=["POST"])
    @require_any_login
    def save_course():
        role = current_role()
        course_id = request.form.get("course_id", type=int)
        chosen_dept = (request.form.get("department") or "").strip()
        if role != "library":
            chosen_dept = role
        elif chosen_dept not in DEPT_LABELS:
            chosen_dept = "registry"

        programme = ", ".join(dict.fromkeys(p.strip() for p in request.form.getlist("programme") if p.strip()))
        course_type = (request.form.get("course_type") or "").strip()
        year_val = request.form.get("year", type=int) or datetime.now().year
        semester = (request.form.get("semester") or "").strip()
        course_code = (request.form.get("course_code") or "").strip()
        course_title = (request.form.get("course_title") or "").strip()
        instructor_code = (request.form.get("instructor_code") or "").strip()
        instructor = (request.form.get("instructor") or "").strip()
        textbook_notes = (request.form.get("textbook_notes") or "").strip()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        if not (programme and semester and course_title):
            flash("請完整填寫修讀課程、年份、學期與科目名稱。", "error")
            return redirect(url_for("manage"))

        try:
            orig_name, stored_name = save_syllabus_file(request.files.get("syllabus_file"))
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("manage"))

        conn = get_db()
        reasons = []
        if course_id:
            existing = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
            if not existing:
                conn.close()
                abort(404)
            if not can_manage_course(existing):
                conn.close()
                flash("您沒有權限修改其他部門的科目。", "error")
                return redirect(url_for("manage"))

            file_changed = bool(stored_name)
            notes_changed = (textbook_notes or "") != (existing["textbook_notes"] or "")
            if file_changed:
                reasons.append("Uploaded / Updated Course Outline")
            if notes_changed:
                reasons.append("Updated Course Notes")

            final_orig = orig_name or existing["syllabus_filename"]
            final_stored = stored_name or existing["syllabus_stored_name"]
            if stored_name and existing["syllabus_stored_name"]:
                old_path = UPLOAD_DIR / existing["syllabus_stored_name"]
                if old_path.exists():
                    old_path.unlink()
            conn.execute(
                """
                UPDATE courses
                SET department=?, programme=?, course_type=?, year=?, semester=?, course_code=?, course_title=?,
                    instructor_code=?, instructor=?, textbook_notes=?, syllabus_filename=?,
                    syllabus_stored_name=?, updated_at=?
                WHERE id=?
                """,
                (
                    chosen_dept,
                    programme,
                    course_type,
                    year_val,
                    semester,
                    course_code,
                    course_title,
                    instructor_code,
                    instructor,
                    textbook_notes,
                    final_orig,
                    final_stored,
                    now_str,
                    course_id,
                ),
            )
            action_label = "Course updated"
        else:
            final_orig = orig_name
            final_stored = stored_name
            reasons.append("新增科目")
            if final_orig:
                reasons.append("上傳{{ tr.th_file }}")
            if textbook_notes:
                reasons.append("Added Course Notes")
            conn.execute(
                """
                INSERT INTO courses (
                    department, programme, course_type, year, semester, course_code, course_title,
                    instructor_code, instructor, textbook_notes, syllabus_filename,
                    syllabus_stored_name, prep_status, library_note, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending', '', ?)
                """,
                (
                    chosen_dept,
                    programme,
                    course_type,
                    year_val,
                    semester,
                    course_code,
                    course_title,
                    instructor_code,
                    instructor,
                    textbook_notes,
                    final_orig,
                    final_stored,
                    now_str,
                ),
            )
            action_label = "Course added"

            _act = session.get("username") or current_role() or "user"
        edit_id = locals().get("edit_id") or locals().get("course_id")
        _tid = edit_id if edit_id else conn.execute("SELECT MAX(id) FROM courses").fetchone()[0]
        _act = locals().get("_act") or session.get("username") or current_role() or ""
        if _tid: conn.execute("UPDATE courses SET updated_by=? WHERE id=?", (_act, _tid))
        def _norm_sem_cb(s):
            s = (s or "").strip().lower()
            if "1st" in s or "semester 1" in s or s == "sem 1": return "sem1"
            if "2nd" in s or "semester 2" in s or s == "sem 2": return "sem2"
            return s
        prev_row = conn.execute("SELECT combined_dept, syllabus_filename, syllabus_stored_name FROM courses WHERE id=?", (_tid,)).fetchone() if _tid else None
        prev_c_dept = (prev_row["combined_dept"] or "").strip() if prev_row else ""
        cur_orig = final_orig if final_stored else ((prev_row["syllabus_filename"] or "").strip() if prev_row else "")
        cur_stored = final_stored if final_stored else ((prev_row["syllabus_stored_name"] or "").strip() if prev_row else "")
        c_dept = (request.form.get("combined_dept") or "").strip()
        valid_c_dept = c_dept if (c_dept and c_dept != chosen_dept and c_dept in DEPT_LABELS and c_dept != "library") else ""
        if _tid:
            conn.execute("UPDATE courses SET combined_dept=? WHERE id=?", (valid_c_dept, _tid))
        if prev_c_dept and prev_c_dept != valid_c_dept:
            old_cands = conn.execute("SELECT id, semester FROM courses WHERE COALESCE(deleted_at,'')='' AND department=? AND year=? AND LOWER(TRIM(COALESCE(course_code,'')))=LOWER(TRIM(?)) AND LOWER(TRIM(COALESCE(course_title,'')))=LOWER(TRIM(?))", (prev_c_dept, year_val, course_code, course_title)).fetchall()
            old_ex = next((c for c in old_cands if _norm_sem_cb(c["semester"]) == _norm_sem_cb(semester)), None)
            if old_ex:
                conn.execute("UPDATE courses SET combined_dept='' WHERE id=?", (old_ex["id"],))
        if valid_c_dept:
            cands = conn.execute("SELECT id, semester, syllabus_filename, syllabus_stored_name FROM courses WHERE COALESCE(deleted_at,'')='' AND department=? AND year=? AND LOWER(TRIM(COALESCE(course_code,'')))=LOWER(TRIM(?)) AND LOWER(TRIM(COALESCE(course_title,'')))=LOWER(TRIM(?))", (valid_c_dept, year_val, course_code, course_title)).fetchall()
            ex_c = next((c for c in cands if _norm_sem_cb(c["semester"]) == _norm_sem_cb(semester)), None)
            if ex_c:
                conn.execute("UPDATE courses SET combined_dept=? WHERE id=?", (chosen_dept, ex_c["id"]))
                if final_stored:
                    conn.execute("UPDATE courses SET syllabus_filename=?, syllabus_stored_name=?, updated_at=?, updated_by=? WHERE id=?", (final_orig, final_stored, now_str, _act, ex_c["id"]))
                elif cur_stored and not (ex_c["syllabus_stored_name"] or "").strip():
                    conn.execute("UPDATE courses SET syllabus_filename=?, syllabus_stored_name=?, updated_at=?, updated_by=? WHERE id=?", (cur_orig, cur_stored, now_str, _act, ex_c["id"]))
                elif not cur_stored and (ex_c["syllabus_stored_name"] or "").strip() and _tid:
                    conn.execute("UPDATE courses SET syllabus_filename=?, syllabus_stored_name=? WHERE id=?", (ex_c["syllabus_filename"], ex_c["syllabus_stored_name"], _tid))
            else:
                conn.execute("INSERT INTO courses (department, programme, year, semester, course_code, course_title, course_type, instructor_code, instructor, textbook_notes, syllabus_filename, syllabus_stored_name, prep_status, library_note, updated_at, updated_by, combined_dept) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, 'Pending', '', ?, ?, ?)", (valid_c_dept, programme, year_val, semester, course_code, course_title, course_type, instructor_code, instructor, cur_orig, cur_stored, now_str, _act, chosen_dept))
        conn.commit()
        conn.close()
        log_audit(DB_PATH, _act, current_role(), "EDIT_COURSE" if edit_id else "ADD_COURSE", f"{course_code} {course_title}".strip(), f"dept={chosen_dept}, year={year_val}")
        if stored_name:
            _schedule_auto_bib_delayed(stored_name, locals().get("old_stored") or "")

        if reasons:
            dept_label = DEPT_LABELS.get(chosen_dept, chosen_dept)
            queue_library_notice(
                {
                    "action": action_label,
                    "dept_label": dept_label,
                    "programme": programme,
                    "course_type": course_type,
                    "year": year_val,
                    "semester": semester,
                    "course_code": course_code,
                    "course_title": course_title,
                    "instructor_code": instructor_code,
                    "instructor": instructor,
                    "reasons": "、".join(reasons),
                    "syllabus_filename": final_orig,
                    "textbook_notes": textbook_notes,
                    "updated_at": now_str,
                }
            )
            flash(
                f"{action_label} successfully (Reason: {'、'.join(reasons)}). Queued for digest email ({DIGEST_DELAY_SECONDS}s delay).",
                "ok",
            )
        else:
            flash(f"{action_label} successfully (No outline file or course notes changed; no notification email sent).", "ok")

        return redirect(url_for("manage"))

    @app.route("/toggle-bib-check/<int:cid>", methods=["POST"])
    @require_any_login
    def toggle_bib_check(cid):
        if current_role() != "library" and session.get("role") != "library" and session.get("user_role") not in ("superadmin", "admin"):
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        conn = get_db()
        row = conn.execute("SELECT id, prep_status FROM courses WHERE id = ?", (cid,)).fetchone()
        if not row:
            conn.close()
            return jsonify({"ok": False, "error": "Not found"}), 404
        new_st = "Pending" if (row["prep_status"] or "").strip() == "Ready" else "Ready"
        actor = session.get("username") or session.get("role") or "library"
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE courses SET prep_status = ?, updated_at = ?, updated_by = ? WHERE id = ?",
            (new_st, now_s, actor, cid),
        )
        conn.commit()
        conn.close()
        return jsonify({"ok": True, "checked": new_st == "Ready", "prep_status": new_st})

    @app.route("/prep/<int:course_id>", methods=["POST"])
    @require_library
    def update_prep(course_id):
        prep_status = (request.form.get("prep_status") or "Pending").strip()
        valid_codes = {code for code, _ in PREP_STATUSES}
        if prep_status not in valid_codes:
            prep_status = "Pending"
        library_note = (request.form.get("library_note") or "").strip()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        conn = get_db()
        cur = conn.execute(
            "UPDATE courses SET prep_status=?, library_note=?, updated_at=? WHERE id=?",
            (prep_status, library_note, now_str, course_id),
        )
        conn.commit()
        conn.close()

        if cur.rowcount == 0:
            abort(404)
        flash("已更新圖書館{{ tr.prep_status }}與備註。", "ok")
        return redirect(url_for("manage"))

    @app.route("/delete/<int:course_id>", methods=["POST"])
    @require_any_login
    def delete_course(course_id):
        conn = get_db()
        row = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        if not row: conn.close(); abort(404)
        if not can_manage_course(row):
            conn.close(); flash("Permission denied.", "error"); return redirect(url_for("manage"))
        actor = session.get("username") or current_role() or "user"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE courses SET deleted_at=?, deleted_by=? WHERE id=?", (now_str, actor, course_id))
        conn.commit(); conn.close()
        log_audit(DB_PATH, actor, current_role(), "TRASH_COURSE", f"{row['course_code']} {row['course_title']}".strip(), f"dept={row['department']}")
        flash("Moved course to Trash (Superadmin can restore).", "ok")
        return redirect(url_for("manage"))
        conn.execute("DELETE FROM courses WHERE id = ?", (course_id,))
        _safe_unlink(conn, row["syllabus_stored_name"])
        conn.commit()
        conn.close()
        flash("已刪除科目與相關{{ tr.th_file }}。", "ok")
        return redirect(url_for("manage"))

    @app.route("/delete-syllabus/<int:course_id>", methods=["POST"])
    @require_any_login
    def delete_course_syllabus(course_id):
        conn = get_db()
        row = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        if not row:
            conn.close()
            abort(404)
        if not can_manage_course(row):
            conn.close()
            flash("您沒有權限修改其他部門的科目。", "error")
            return redirect(request.form.get("next_url") or url_for("manage"))

        old_stored = (row["syllabus_stored_name"] or "").strip()
        old_orig = (row["syllabus_filename"] or "").strip()
        if not old_stored:
            conn.close()
            flash("此課程目前沒有已上傳的大綱檔案。", "error")
            return redirect(request.form.get("next_url") or url_for("manage"))

        actor = session.get("username") or current_role() or "user"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE courses SET syllabus_filename='', syllabus_stored_name='', updated_at=? WHERE id=?",
            (now_str, course_id),
        )

        synced_depts = []
        for sr in conn.execute(
            "SELECT id, department FROM courses WHERE id!=? AND syllabus_stored_name=?",
            (course_id, old_stored),
        ).fetchall():
            conn.execute(
                "UPDATE courses SET syllabus_filename='', syllabus_stored_name='', updated_at=? WHERE id=?",
                (now_str, sr["id"]),
            )
            synced_depts.append(DEPT_LABELS.get(sr["department"], sr["department"]))

        _safe_unlink(conn, old_stored)
        conn.commit()
        conn.close()

        sname = Path(old_stored).name
        try:
            if "_with_auto_bib_queue_flock" in globals():
                def _rm_q():
                    q = _read_auto_bib_queue_unlocked()
                    if sname in q:
                        del q[sname]
                        _write_auto_bib_queue_unlocked(q)
                _with_auto_bib_queue_flock(_rm_q)
        except Exception:
            pass
        try:
            _auto_bib_cache_path(sname).unlink(missing_ok=True)
        except Exception:
            pass
        try:
            import bib_extract
            with bib_extract._CACHE_LOCK:
                c = bib_extract._load_cache()
                for k in [k for k in c if k.startswith(sname + ":")]:
                    del c[k]
                bib_extract._save_cache(c)
        except Exception:
            pass

        log_audit(
            DB_PATH,
            actor,
            current_role(),
            "REMOVE_SYLLABUS",
            f"{row['course_code']} {row['course_title']}".strip(),
            f"removed={old_orig or sname}",
        )
        sync_msg = f" (同步清除: {', '.join(dict.fromkeys(synced_depts))})" if synced_depts else ""
        flash(f"已移除課綱檔案：{old_orig or sname}{sync_msg}", "ok")
        return redirect(request.form.get("next_url") or url_for("manage"))

    @app.route("/quick-upload/<int:course_id>", methods=["POST"])
    @require_any_login
    def quick_upload_course(course_id):
        conn = get_db()
        row = conn.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        if not row:
            conn.close()
            abort(404)
        if not can_manage_course(row):
            conn.close()
            flash("您沒有權限修改其他部門的科目。", "error")
            return redirect(request.form.get("next_url") or url_for("manage"))

        try:
            orig_name, stored_name = save_syllabus_file(request.files.get("syllabus_file"))
        except ValueError as exc:
            conn.close()
            flash(str(exc), "error")
            return redirect(request.form.get("next_url") or url_for("manage"))

        if not stored_name:
            conn.close()
            flash("請先選擇要上傳的課綱檔案。", "error")
            return redirect(request.form.get("next_url") or url_for("manage"))

        old_stored = row["syllabus_stored_name"] or ""

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            UPDATE courses
            SET syllabus_filename=?, syllabus_stored_name=?, updated_at=?
            WHERE id=?
            """,
            (orig_name, stored_name, now_str, course_id),
        )
        synced_depts = _sync_shared_syllabus(conn, course_id, row["course_code"], row["year"], row["semester"], row["instructor"], orig_name, stored_name, old_stored, now_str)
        if old_stored and old_stored != stored_name:
            _safe_unlink(conn, old_stored)
        conn.commit()
        conn.close()
        if stored_name:
            _schedule_auto_bib_delayed(stored_name, old_stored)

        dept_label = DEPT_LABELS.get(row["department"], row["department"])
        queue_library_notice(
            {
                "action": "更新科目",
                "dept_label": dept_label,
                "programme": row["programme"],
                "course_type": row["course_type"],
                "year": row["year"],
                "semester": row["semester"],
                "course_code": row["course_code"],
                "course_title": row["course_title"],
                "instructor_code": row["instructor_code"],
                "instructor": row["instructor"],
                "reasons": "Uploaded / Updated Course Outline",
                "syllabus_filename": orig_name,
                "textbook_notes": row["textbook_notes"],
                "updated_at": now_str,
            }
        )
        sync_msg = f" (Synced to: {', '.join(synced_depts)})" if synced_depts else ""
        flash(f"Updated syllabus for {row['course_title']}: {orig_name}{sync_msg}", "ok")
        return redirect(request.form.get("next_url") or url_for("manage"))

    @app.route("/export-missing")
    @require_any_login
    def export_missing_csv():
        import csv, io
        from flask import Response
        role = current_role()
        dept = (request.args.get("dept") or "").strip()
        yr = (request.args.get("year") or "").strip()
        sql = "SELECT department,programme,year,semester,course_code,course_title,course_type,instructor,textbook_notes FROM courses WHERE COALESCE(deleted_at,'')='' AND TRIM(COALESCE(syllabus_stored_name,''))=''"
        params = []
        if role != "library":
            sql += " AND department=?"
            params.append(role)
        elif dept in DEPT_LABELS:
            sql += " AND department=?"
            params.append(dept)
        if yr.isdigit():
            sql += " AND year=?"
            params.append(int(yr))
        sql += " ORDER BY department ASC, year DESC, semester ASC, course_code ASC"
        conn = get_db()
        rows = conn.execute(sql, params).fetchall()
        conn.close()
        buf = io.StringIO()
        buf.write("\ufeff")
        w = csv.writer(buf)
        w.writerow(["Department","Programme","Year","Semester","Course Code","Course Title","Category","Lecturer","Notes"])
        for r in rows:
            d = "In Campus" if r["department"] == "registry" else DEPT_LABELS.get(r["department"], r["department"])
            w.writerow([d, r["programme"], r["year"], r["semester"], r["course_code"], r["course_title"], r["course_type"], r["instructor"], r["textbook_notes"]])
        fn = f"missing_course_outlines_{datetime.now().strftime('%Y%m%d')}.csv"
        return Response(buf.getvalue(), mimetype="text/csv; charset=utf-8", headers={"Content-Disposition": f"attachment; filename={fn}"})

    @app.route("/api/batch-upload-syllabus", methods=["POST"])
    @require_any_login
    def api_batch_upload_syllabus():
        if current_role() != "library" and session.get("user_role") not in ("superadmin", "admin"):
            return {"ok": False, "error": "Permission denied."}, 403

        f = request.files.get("file")
        if not f or not f.filename:
            return {"ok": False, "error": "No file received."}, 400

        default_dept = (request.form.get("default_dept") or "AUTO").strip()
        fallback_year = request.form.get("fallback_year", type=int) or datetime.now().year
        fallback_semester = (request.form.get("fallback_semester") or "1st Semester").strip()
        prep_status = (request.form.get("prep_status") or "Pending").strip()
        if prep_status not in ("Ready", "Pending", "Checking", "Ordering"):
            prep_status = "Pending"
        notify_mode = (request.form.get("notify_mode") or "silent").strip().lower()
        actor = session.get("username") or current_role() or "admin"

        orig_name = Path(f.filename).name
        ext = Path(orig_name).suffix.lower()

        # 若上傳的是 ZIP 壓縮包，自動解壓內部所有 PDF/DOCX/TXT 逐一匯入
        if ext == ".zip":
            import zipfile, io
            results = []
            raw_bytes = f.read()
            try:
                with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
                    for info_z in zf.infolist():
                        if info_z.is_dir():
                            continue
                        inner_name = Path(info_z.filename).name
                        if not inner_name or inner_name.startswith(".") or "__MACOSX" in info_z.filename:
                            continue
                        inner_ext = Path(inner_name).suffix.lower()
                        if inner_ext not in (".pdf", ".docx", ".doc", ".txt"):
                            continue
                        safe_base = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(inner_name).stem).strip("_") or "syllabus"
                        stored_name = f"{uuid.uuid4().hex[:12]}_{safe_base}{inner_ext}"
                        (UPLOAD_DIR / stored_name).write_bytes(zf.read(info_z.filename))
                        res_item = _ingest_one_syllabus_file(
                            inner_name, stored_name, default_dept, fallback_year, fallback_semester, prep_status, notify_mode, actor
                        )
                        results.append(res_item)
            except Exception as exc:
                return {"ok": False, "error": f"ZIP extract failed: {exc}"}, 400
            return {"ok": True, "batch": True, "items": results}

        if ext not in (".pdf", ".docx", ".doc", ".txt"):
            return {"ok": False, "error": f"Unsupported file format: {ext}"}, 400

        try:
            saved_orig, stored_name = save_syllabus_file(f)
            res_item = _ingest_one_syllabus_file(
                saved_orig, stored_name, default_dept, fallback_year, fallback_semester, prep_status, notify_mode, actor
            )
            return {"ok": True, "batch": False, "items": [res_item]}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}, 500

    @app.route("/api/batch-upload-summary", methods=["POST"])
    @require_any_login
    def api_batch_upload_summary():
        if current_role() != "library" and session.get("user_role") not in ("superadmin", "admin"):
            return {"ok": False, "error": "Permission denied."}, 403
        payload = request.get_json(silent=True) or {}
        items = payload.get("items") or []
        if not items:
            return {"ok": True, "sent": False}
        lines = [
            f"已完成批量匯入歷年／學期課綱（共 {len(items)} 筆，已合併為單一總結通知，避免逐筆洗版）：\n"
        ]
        for i, it in enumerate(items[:100], start=1):
            lines.append(
                f"{i}. [{it.get('action','')}] {it.get('year','')} {it.get('semester','')} | "
                f"{it.get('department','')} | {it.get('course_code','')} {it.get('course_title','')} "
                f"({it.get('instructor','')}) — 檔名：{it.get('filename','')}"
            )
        if len(items) > 100:
            lines.append(f"... 其餘 {len(items) - 100} 筆請登入後台檢視。")
        lines.append(f"\n系統網址：{PUBLIC_BASE_URL}")
        try:
            _send_email_now(f"[STM Library] 課綱批量匯入完成總結（共 {len(items)} 筆）", "\n".join(lines))
            return {"ok": True, "sent": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}, 500

    @app.route("/bulk-import", methods=["POST"])
    def bulk_import():
        if not current_role(): return redirect(url_for("login"))
        lines = request.form.get("bulk_data", "").strip().splitlines()
        conn = get_db(); now = datetime.now().strftime("%Y-%m-%d %H:%M:%S"); added = 0
        for line in lines:
            parts = [x.strip() for x in line.split("|")]
            if len(parts) < 6: continue
            dept, prog, yr, sem, code, title = parts[:6]
            ctype = parts[6] if len(parts) > 6 else ""
            inst = parts[7] if len(parts) > 7 else ""
            notes = parts[8] if len(parts) > 8 else ""
            if not conn.execute("SELECT 1 FROM courses WHERE department=? AND year=? AND semester=? AND course_code=? AND course_title=?", (dept, int(yr), sem, code, title)).fetchone():
                conn.execute("INSERT INTO courses (department,programme,year,semester,course_code,course_title,course_type,instructor,textbook_notes,prep_status,updated_at) VALUES (?,?,?,?,?,?,?,?,?,'Pending',?)", (dept, prog, int(yr), sem, code, title, ctype, inst, notes, now))
                added += 1
        conn.commit(); flash(f"Bulk imported {added} courses.", "ok")
        return redirect(url_for("manage"))

    @app.route("/manage/users", methods=["POST"])
    def manage_users():
        if session.get("role") != "library" and session.get("user_role") != "superadmin": return redirect(url_for("manage"))
        act = request.form.get("action")
        if act == "save":
            u, d, ur, pw = (request.form.get("username") or "").strip(), (request.form.get("department") or "").strip(), (request.form.get("user_role") or "editor").strip(), request.form.get("password") or ""
            if u and d in DEPT_LABELS:
                ok = upsert_user(DB_PATH, u, d, pw, ur)
                flash(f"Saved user: {u} ({ur.upper()})" if ok else "Password is required for a new user.", "ok" if ok else "error")
        elif act == "delete":
            delete_user(DB_PATH, request.form.get("uid", type=int)); flash("Deleted user.", "ok")
        return redirect(url_for("manage") + "#sa-users")
        act = request.form.get("action")
        if act == "save":
            u, d, pw = (request.form.get("username") or "").strip(), (request.form.get("department") or "").strip(), request.form.get("password") or ""
            if u and d in DEPT_LABELS and pw:
                upsert_user(DB_PATH, u, d, pw)
                flash(f"已更新帳號：{u}", "ok")
        elif act == "delete":
            delete_user(DB_PATH, request.form.get("uid", type=int))
            flash("已刪除帳號。", "ok")
        return redirect(url_for("manage"))

    @app.route("/manage/change-password", methods=["POST"])
    def manage_change_password():
        uname = session.get("username") or session.get("role")
        if not uname: return redirect(url_for("login"))
        op, np1, np2 = request.form.get("old_pwd", ""), request.form.get("new_pwd", ""), request.form.get("confirm_pwd", "")
        if not np1 or np1 != np2:
            flash("兩次輸入的新密碼不一致或為空。", "error")
        elif change_own_password(DB_PATH, uname, op, np1):
            flash("密碼已成功更新！下次請使用新密碼登入。", "ok")
        else:
            flash("舊密碼錯誤，請重新確認。", "error")
        return redirect(url_for("manage"))

    @app.route("/manage/programmes", methods=["POST"])
    def manage_programmes():
        if not session.get("role"):
            return redirect(url_for("manage"))
        act = request.form.get("action")
        name = (request.form.get("programme_name") or "").strip()
        new_name = (request.form.get("new_programme_name") or "").strip()
        cat = (request.form.get("category") or "").strip()
        if act == "add" and name:
            flash(f"Added programme: {name}" if add_programme(DB_PATH, name, cat or None) else f"Programme already exists: {name}", "ok")
        elif act == "rename" and name and new_name:
            ok, msg = rename_programme(DB_PATH, name, new_name, cat or None)
            flash(msg, "ok" if ok else "err")
        elif act == "set_category" and name and cat:
            if update_programme_category(DB_PATH, name, cat):
                flash(f"Moved {name} to {cat}", "ok")
        elif act == "delete" and name:
            delete_programme(DB_PATH, name); flash(f"Deleted programme: {name}", "ok")
        return redirect(url_for("manage") + "#sa-progs")

    @app.route("/api/manage/programmes", methods=["POST"])
    def api_manage_programmes():
        from flask import jsonify
        if not session.get("role"):
            return jsonify({"ok": False, "error": "Please log in first."}), 401
        data = request.get_json(silent=True) or {}
        act = (data.get("action") or "").strip()
        name = (data.get("name") or "").strip()
        new_name = (data.get("new_name") or "").strip()
        cat = (data.get("category") or "").strip()
        msg = ""
        if act == "add":
            if not name:
                return jsonify({"ok": False, "error": "Programme name is required."}), 400
            if not add_programme(DB_PATH, name, cat or None):
                return jsonify({"ok": False, "error": f"Programme '{name}' already exists."}), 400
            msg = f"Added {name}"
        elif act == "rename":
            ok, msg = rename_programme(DB_PATH, name, new_name, cat or None)
            if not ok:
                return jsonify({"ok": False, "error": msg}), 400
        elif act == "delete":
            if not name:
                return jsonify({"ok": False, "error": "Programme name is required."}), 400
            delete_programme(DB_PATH, name)
            msg = f"Deleted {name}"
        elif act != "list":
            return jsonify({"ok": False, "error": "Invalid action."}), 400
        grouped = [{"category": c, "items": items} for c, items in list_programmes_grouped(DB_PATH)]
        return jsonify({
            "ok": True,
            "message": msg,
            "grouped": grouped,
            "categories": PROGRAMME_CATEGORIES,
        })

    @app.route("/manage/categories", methods=["POST"])
    def manage_categories():
        if session.get("role") != "library": return redirect(url_for("manage"))
        act = request.form.get("action")
        name = (request.form.get("category_name") or "").strip()
        if act == "add" and name:
            flash(f"Added category: {name}" if add_category(DB_PATH, name) else f"Category already exists: {name}", "ok")
        elif act == "delete" and name:
            delete_category(DB_PATH, name); flash(f"Deleted category: {name}", "ok")
        return redirect(url_for("manage") + "#category-manager")

    @app.route("/manage/lecturers", methods=["POST"])
    def manage_lecturers():
        if session.get("role") != "library": return redirect(url_for("manage"))
        act = request.form.get("action")
        name = (request.form.get("lecturer_name") or "").strip()
        if act == "add" and name:
            flash(f"Added lecturer: {name}" if add_lecturer(DB_PATH, name) else f"Lecturer already exists: {name}", "ok")
        elif act == "delete" and name:
            delete_lecturer(DB_PATH, name); flash(f"Deleted lecturer: {name}", "ok")
        return redirect(url_for("manage") + "#lecturer-manager")

    @app.route("/manage/lecturers/merge", methods=["POST"])
    def manage_lecturers_merge():
        if session.get("role") != "library" and session.get("user_role") != "superadmin": return redirect(url_for("manage"))
        src, dst = request.form.get("src_lecturer", ""), request.form.get("dst_lecturer", "")
        cnt = merge_lecturers(DB_PATH, src, dst)
        flash(f"Merged '{src}' into '{dst}' ({cnt} courses updated).", "ok")
        return redirect(url_for("manage") + "#lecturer-manager")


    @app.route("/manage/lecturers/aliases", methods=["POST"])
    def manage_lecturers_aliases():
        if session.get("role") != "library" and session.get("user_role") != "superadmin":
            return redirect(url_for("manage"))
        act = (request.form.get("action") or "").strip()
        if act == "add":
            ok, msg = core.add_alias_group(DB_PATH, request.form.get("aliases", ""))
            flash(msg, "ok" if ok else "err")
        elif act == "delete":
            gid = request.form.get("group_id", "")
            if str(gid).isdigit() and core.delete_alias_group(DB_PATH, int(gid)):
                flash("Removed lecturer alias link.", "ok")
        return redirect(url_for("manage") + "#lecturer-manager")

    @app.route("/manage/rollover", methods=["POST"])
    def manage_rollover():
        if session.get("role") != "library" and session.get("user_role") != "superadmin": return redirect(url_for("manage"))
        dept, fy, ty, sem = request.form.get("dept", "ALL"), request.form.get("from_year", type=int), request.form.get("to_year", type=int), request.form.get("semester", "ALL")
        if fy and ty and fy != ty:
            cnt = rollover_courses(DB_PATH, dept, fy, ty, sem)
            flash(f"Rollover complete: copied {cnt} courses from {fy} to {ty} (outlines cleared).", "ok")
        return redirect(url_for("manage") + "#rollover-manager")

    @app.route("/manage/trash/<act>/<int:cid>", methods=["POST"])
    def manage_trash(act, cid):
        if session.get("role") != "library" and session.get("user_role") != "superadmin": return redirect(url_for("manage"))
        actor = session.get("username") or "library"
        if act == "restore":
            lbl = restore_course(DB_PATH, cid); log_audit(DB_PATH, actor, "superadmin", "RESTORE_COURSE", lbl); flash(f"Restored: {lbl}", "ok")
        elif act == "purge":
            lbl = purge_course(DB_PATH, cid, UPLOAD_DIR); log_audit(DB_PATH, actor, "superadmin", "PURGE_COURSE", lbl); flash(f"Permanently deleted: {lbl}", "ok")
        return redirect(url_for("manage") + "#trash-manager")
    _install_stm_extended_routes(app)

# === STM_MULTI_LECTURER_AND_LISTS_ROUTES ===
def _stm_get_db_path() -> str:
    import sys as _sys
    from pathlib import Path as _Path
    if "DB_PATH" in globals() and globals()["DB_PATH"]:
        return str(globals()["DB_PATH"])
    app_mod = _sys.modules.get("app")
    if app_mod and getattr(app_mod, "DB_PATH", None):
        return str(getattr(app_mod, "DB_PATH"))
    for cand in ("/app/data/syllabus.db", "data/syllabus.db", "syllabus.db"):
        if _Path(cand).exists():
            return cand
    return "/app/data/syllabus.db"

def _stm_can_manage_lists() -> bool:
    from flask import session as _sess
    import smart_lists as _sl
    if hasattr(_sl, "can_access_smart_lists"):
        return _sl.can_access_smart_lists(_sess)
    return any(str(_sess.get(k) or "").strip() for k in ("role", "user_role", "department", "dept", "user", "username")) or bool(_sess.get("logged_in"))


def _install_stm_extended_routes(flask_app):
    from flask import request as _req, jsonify as _jsonify
    if getattr(flask_app, "_stm_ext_routes_installed", False):
        return
    flask_app._stm_ext_routes_installed = True

    existing_rules = {r.rule for r in flask_app.url_map.iter_rules()}
    existing_eps = set(flask_app.view_functions.keys())

    if "/api/smart-lists/set-lecturer-code" not in existing_rules and "api_smart_lists_set_lecturer_code" not in existing_eps:
        @flask_app.route("/api/smart-lists/set-lecturer-code", methods=["POST"], endpoint="stm_api_set_lecturer_code")
        def _stm_api_set_lecturer_code():
            if not _stm_can_manage_lists():
                return _jsonify({"ok": False, "error": "Permission denied"}), 403
            import smart_lists as _sl
            data = _req.get_json(silent=True) or _req.form or {}
            lecturer = (data.get("lecturer") or data.get("name") or "").strip()
            code = (data.get("lecturer_code") or data.get("code") or "").strip()
            res = _sl.set_lecturer_code_in_db(_stm_get_db_path(), lecturer, code)
            return _jsonify(res), (200 if res.get("ok") else 400)

    if "/api/smart-lists/mutate" not in existing_rules and "stm_api_smart_lists_mutate" not in existing_eps:
        @flask_app.route("/api/smart-lists/mutate", methods=["POST"], endpoint="stm_api_smart_lists_mutate")
        def _stm_api_smart_lists_mutate():
            if not _stm_can_manage_lists():
                return _jsonify({"ok": False, "error": "Permission denied"}), 403
            import smart_lists as _sl
            data = _req.get_json(silent=True) or _req.form or {}
            list_type = (data.get("list_type") or data.get("type") or "").strip()
            action = (data.get("action") or "edit").strip()
            old_val = (data.get("old_value") or data.get("old") or data.get("name") or "").strip()
            new_val = (data.get("new_value") or data.get("new") or "").strip()
            extra_name = (data.get("extra_name") or data.get("lecturer") or "").strip()
            res = _sl.mutate_smart_list_item(_stm_get_db_path(), list_type, action, old_val, new_val, extra_name)
            return _jsonify(res), (200 if res.get("ok") else 400)

    if "/api/smart-lists/aliases" not in existing_rules and "stm_api_smart_lists_aliases" not in existing_eps:
        @flask_app.route("/api/smart-lists/aliases", methods=["GET", "POST"], endpoint="stm_api_smart_lists_aliases")
        def _stm_api_smart_lists_aliases():
            if not _stm_can_manage_lists():
                return _jsonify({"ok": False, "error": "Permission denied"}), 403
            import smart_lists as _sl
            if _req.method == "GET":
                res = _sl.manage_bilingual_aliases(_stm_get_db_path(), "get")
                return _jsonify(res), 200
            data = _req.get_json(silent=True) or _req.form or {}
            action = (data.get("action") or "add").strip()
            aliases = (data.get("aliases") or "").strip()
            try:
                grp_idx = int(data.get("group_index", -1))
            except Exception:
                grp_idx = -1
            res = _sl.manage_bilingual_aliases(_stm_get_db_path(), action, aliases, grp_idx)
            return _jsonify(res), (200 if res.get("ok") else 400)

    @flask_app.after_request
    def _stm_after_request_hooks(response):
        import json as _json
        try:
            p = (_req.path or "").rstrip("/")

            # 1. Sync Superadmin Link Bilingual Aliases form directly to lecturers DB & shared codes
            if _req.method == "POST" and response.status_code < 400 and p == "/manage/lecturers/aliases":
                act = (_req.form.get("action") or "add").strip().lower()
                aliases_str = (_req.form.get("aliases") or "").strip()
                if act == "add" and aliases_str:
                    import smart_lists as _sl_al
                    _sl_al.sync_bilingual_alias_group_to_db(_stm_get_db_path(), aliases_str)

            # 2. Sync multi-lecturer codes when a course is saved
            if _req.method == "POST" and response.status_code < 400 and p in ("/manage", "/save", "/manage/save"):
                inst = (_req.form.get("instructor") or "").strip()
                icode = (_req.form.get("instructor_code") or "").strip()
                if inst and (any(sep in inst for sep in (",", ";", "/")) or icode):
                    import smart_lists as _sl_ml
                    _sl_ml.sync_multi_lecturer_codes_on_course_save(_stm_get_db_path(), inst, icode)

            # 3. Ensure /api/manage/smart-lists respects blocklist & includes alias_groups
            if p == "/api/manage/smart-lists" and response.status_code == 200 and response.is_json:
                payload = response.get_json(silent=True)
                if isinstance(payload, dict) and any(k in payload for k in ("course_codes", "course_titles", "lecturers", "lecturer_codes")):
                    import smart_lists as _sl_bl
                    filtered = _sl_bl.filter_lists_with_blocklist(_stm_get_db_path(), payload)
                    response.set_data(_json.dumps(filtered, ensure_ascii=False))
        except Exception:
            pass
        return response
