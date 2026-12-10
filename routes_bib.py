from site_config import get_site_config as _get_site_cfg
import os
import re
import json
import ssl
import difflib
import urllib.request
import urllib.parse
import urllib.error
import concurrent.futures
from pathlib import Path
import re
"""書目抽取、Koha OPAC 比對、批次重讀與勾選寄信路由模組。"""



def _norm_valid_isbn(code: str) -> str:
    s = re.sub(r"[^0-9Xx]", "", str(code or "")).upper()
    if len(s) == 13 and s.isdigit() and s.startswith(("978", "979")):
        total = sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(s[:12]))
        chk = (10 - (total % 10)) % 10
        return s if chk == int(s[12]) else ""
    if len(s) == 10 and s[:9].isdigit() and (s[9].isdigit() or s[9] == "X"):
        total = sum(int(s[i]) * (10 - i) for i in range(9))
        last = 10 if s[9] == "X" else int(s[9])
        return s if (total + last) % 11 == 0 else ""
    return ""


def _title_similar(a: str, b: str) -> bool:
    import difflib
    na = re.sub(r"[^\w\s\u4e00-\u9fff]", " ", str(a or "").lower())
    nb = re.sub(r"[^\w\s\u4e00-\u9fff]", " ", str(b or "").lower())
    na = re.sub(r"\s+", " ", na).strip()
    nb = re.sub(r"\s+", " ", nb).strip()
    if not na or not nb:
        return False
    if na in nb or nb in na:
        return True
    if difflib.SequenceMatcher(None, na, nb).ratio() >= 0.55:
        return True
    ta = set(na.split())
    tb = set(nb.split())
    if ta and tb and len(ta & tb) / min(len(ta), len(tb)) >= 0.5:
        return True
    return False


def register_bib_routes(app, core):
    Path = core.Path
    UPLOAD_DIR = core.UPLOAD_DIR
    _auto_bib_cache_path = core._auto_bib_cache_path
    _auto_bib_sig = core._auto_bib_sig
    _build_auto_bib_csv_bytes = core._build_auto_bib_csv_bytes
    _run_auto_bib_and_match = core._run_auto_bib_and_match
    abort = core.abort
    current_role = core.current_role
    get_db = core.get_db
    jsonify = core.jsonify
    os = core.os
    re = core.re
    request = core.request
    require_any_login = core.require_any_login
    session = core.session

    @app.route("/api/auto-bib-csv/<path:stored_name>")
    def api_auto_bib_csv(stored_name):
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", str(stored_name or "").strip())
        sig = (request.args.get("sig") or "").strip()
        authed = (
            session.get("role") == "library"
            or session.get("user_role") in ("superadmin", "admin")
            or (sig and sig == _auto_bib_sig(safe))
        )
        if not authed:
            abort(403)
        if not safe or not (UPLOAD_DIR / safe).exists():
            abort(404)
        csv_bytes = _build_auto_bib_csv_bytes(safe)
        from flask import Response
        dl_name = f"{Path(safe).stem}_bib_opac.csv"
        return Response(
            csv_bytes,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{dl_name}"'},
        )

    @app.route("/api/match-koha", methods=["POST"])
    @require_any_login
    def api_match_koha():
        if current_role() != "library":
            return {"ok": False, "error": "Library staff access required."}, 403
        import bib_extract
        payload = request.get_json(silent=True) or {}
        try:
            return {
                "ok": True,
                "required": bib_extract.match_koha_items(payload.get("required") or []),
                "assigned": bib_extract.match_koha_items(payload.get("assigned") or []),
                "recommended": bib_extract.match_koha_items(payload.get("recommended") or []),
            }
        except Exception as e:
            return {"ok": False, "error": f"Koha match failed: {e}"}

    @app.route("/api/extract-bib/<int:course_id>", methods=["POST"])
    @require_any_login
    def api_extract_bib(course_id):
        if current_role() != "library":
            return {"ok": False, "error": "Library staff access required."}, 403
        import bib_extract
        conn = get_db()
        row = conn.execute("SELECT course_code, course_title, syllabus_stored_name FROM courses WHERE id=?", (course_id,)).fetchone()
        conn.close()
        if not row or not (row["syllabus_stored_name"] or "").strip():
            return {"ok": False, "error": "No uploaded syllabus file for this course."}, 404
        sname = Path(row["syllabus_stored_name"]).name
        payload_eb = request.get_json(silent=True) or {}
        force_eb = str(request.args.get("force") or payload_eb.get("force") or "").lower() in ("1", "true", "yes")
        cpath_eb = _auto_bib_cache_path(sname)
        if force_eb or (cpath_eb.exists() and '"total": 0' in cpath_eb.read_text(encoding="utf-8", errors="ignore")):
            cpath_eb.unlink(missing_ok=True)
            bib_extract.clear_file_cache(sname)
        force_flag = bool((request.get_json(silent=True) or {}).get("force"))
        if force_flag:
            _auto_bib_cache_path(sname).unlink(missing_ok=True)
            try:
                with bib_extract._CACHE_LOCK:
                    c = bib_extract._load_cache()
                    for k in [k for k in c if k.startswith(sname + ":")]:
                        del c[k]
                    bib_extract._save_cache(c)
            except Exception:
                pass
        try:
            cached = _run_auto_bib_and_match(sname) or {}
            items = cached.get("items") or []
            req_l, asg_l, rec_l = [], [], []
            for it in items:
                cat = str(it.get("_category") or "").lower()
                if "assigned" in cat or "red" in cat:
                    asg_l.append(it)
                elif "required" in cat:
                    req_l.append(it)
                else:
                    rec_l.append(it)
            try:
                _mark_items_in_pool(req_l + asg_l + rec_l)
            except Exception:
                pass
            data = {
                "ok": True,
                "required": req_l,
                "assigned": asg_l,
                "recommended": rec_l,
                "cached": True,
            }
        except Exception as e:
            data = {"ok": False, "error": f"Extraction error: {e}"}
        data["course"] = f"{row['course_code']} {row['course_title']}".strip()
        return data

    @app.route("/api/batch-extract-bib", methods=["POST"])
    @require_any_login
    def api_batch_extract_bib():
        if current_role() != "library" and session.get("role") != "library" and session.get("user_role") not in ("superadmin", "admin"):
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        payload = request.get_json(silent=True) or {}
        mode = (payload.get("mode") or "unread").strip().lower()
        req_ids = [int(x) for x in (payload.get("course_ids") or []) if str(x).isdigit()]
        conn = get_db()
        rows = conn.execute("SELECT id, course_code, course_title, syllabus_stored_name FROM courses WHERE COALESCE(deleted_at,'')='' AND TRIM(COALESCE(syllabus_stored_name,''))!='' ORDER BY course_code ASC, id ASC").fetchall()
        conn.close()
        id_set = set(req_ids)
        auto_dir = Path("/app/data/auto_bib")
        seen_files, targets = set(), []
        for r in rows:
            if mode == "selected" and int(r["id"]) not in id_set:
                continue
            sn = Path(str(r["syllabus_stored_name"] or "")).name
            if not sn or sn in seen_files or not (UPLOAD_DIR / sn).is_file():
                continue
            if mode == "unread" and (auto_dir / f"{sn}.json").exists():
                continue
            seen_files.add(sn)
            targets.append((int(r["id"]), r["course_code"] or "", r["course_title"] or "", sn))
        if mode in ("force", "selected"):
            for _, _, _, sn in targets:
                (auto_dir / f"{sn}.json").unlink(missing_ok=True)
                try:
                    import bib_extract
                    with bib_extract._CACHE_LOCK:
                        c = bib_extract._load_cache()
                        for k in [k for k in c if k.startswith(sn + ":")]:
                            del c[k]
                        bib_extract._save_cache(c)
                except Exception:
                    pass
        processed = tot_items = tot_m = tot_u = tot_nf = 0
        errors = []
        for cid, code, title, sn in targets:
            try:
                data = _run_auto_bib_and_match(sn) or {}
                cnt = data.get("counts") or {}
                tot_items += len(data.get("items") or [])
                tot_m += int(cnt.get("matched", 0) or 0)
                tot_u += int(cnt.get("uncertain", 0) or 0)
                tot_nf += int(cnt.get("not_found", 0) or 0)
                processed += 1
            except Exception as e:
                errors.append(f"{code or cid}: {e}")
        return jsonify({"ok": True, "mode": mode, "processed": processed, "total_items": tot_items, "counts": {"matched": tot_m, "uncertain": tot_u, "not_found": tot_nf}, "errors": errors[:10]})

    @app.route("/api/send-selected-bib-email", methods=["POST"])
    @require_any_login
    def api_send_selected_bib_email():
        if session.get("role") != "library" and session.get("user_role") not in ("superadmin", "admin"):
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        course_ids = [int(x) for x in ((request.get_json(silent=True) or {}).get("course_ids") or []) if str(x).isdigit()]
        if not course_ids:
            return jsonify({"ok": False, "error": "請先勾選至少一門課綱。"}), 400
        ph = ",".join("?" for _ in course_ids)
        conn = get_db()
        rows = conn.execute(
            f"SELECT id, course_code, course_title, year, semester, instructor, syllabus_stored_name FROM courses WHERE COALESCE(deleted_at,'')='' AND id IN ({ph}) ORDER BY course_code ASC, id ASC",
            course_ids,
        ).fetchall()
        conn.close()
        if not rows:
            return jsonify({"ok": False, "error": "找不到勾選的科目。"}), 404

        import html as _html
        import csv
        import io

        plain_lines = [
            "Hello Seminary Library Team,",
            "",
            f"Selected course bibliography & Koha OPAC summary ({len(rows)} course(s)):",
            "",
        ]
        cards_html = []
        attachments = []
        tot_items = tot_m = tot_u = tot_nf = 0

        for idx, r in enumerate(rows, 1):
            code = (r["course_code"] or f"COURSE-{r['id']}").strip()
            title = (r["course_title"] or "").strip()
            sem = f"{r['year'] or ''} {r['semester'] or ''}".strip()
            instr = (r["instructor"] or "").strip()
            sn = Path(str(r["syllabus_stored_name"] or "")).name
            data = _run_auto_bib_and_match(sn) if sn else {}
            items = data.get("items") or []
            cnt = data.get("counts") or {}
            m_cnt = int(cnt.get("matched", 0) or 0)
            u_cnt = int(cnt.get("uncertain", 0) or 0)
            nf_cnt = int(cnt.get("not_found", 0) or 0)
            tot_items += len(items)
            tot_m += m_cnt
            tot_u += u_cnt
            tot_nf += nf_cnt

            plain_lines.append(f"{idx}. [{code}] {title} ({sem}) - {instr}")
            plain_lines.append(f"   Items: {len(items)} | Matched: {m_cnt}, Check: {u_cnt}, Not Found: {nf_cnt}")

            item_rows_html = []
            if items:
                buf = io.StringIO()
                w = csv.writer(buf)
                w.writerow(["Course Code", "Course Title", "Category", "Title", "Author", "Publisher", "Year", "ISBN", "Koha Status", "Call Number", "OPAC URL"])
                for b_idx, it in enumerate(items, 1):
                    st = str(it.get("koha_status") or "not_found").lower()
                    if st == "matched":
                        st_badge = '<span style="background:#dcfce7;color:#166534;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;">Matched</span>'
                    elif st == "uncertain":
                        st_badge = '<span style="background:#fef3c7;color:#92400e;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;">Check</span>'
                    else:
                        st_badge = '<span style="background:#fee2e2;color:#991b1b;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;">Not Found</span>'
                    b_title = _html.escape(str(it.get("title") or ""))
                    b_meta = _html.escape(" · ".join(x for x in [it.get("author"), it.get("publisher"), it.get("year")] if x))
                    b_cn = _html.escape(str(it.get("call_number") or ""))
                    cn_html = f'<div style="font-size:11px;color:#0f766e;margin-top:2px;">Call No: <strong>{b_cn}</strong></div>' if b_cn else ""
                    item_rows_html.append(
                        f'<tr><td style="padding:8px 10px;border-top:1px solid #f1f5f9;vertical-align:top;width:24px;color:#64748b;font-size:12px;">{b_idx}.</td>'
                        f'<td style="padding:8px 6px;border-top:1px solid #f1f5f9;vertical-align:top;">'
                        f'<div style="font-size:13px;font-weight:600;color:#0f172a;">{b_title}</div>'
                        f'<div style="font-size:12px;color:#475569;margin-top:2px;">{b_meta}</div>{cn_html}</td>'
                        f'<td style="padding:8px 10px;border-top:1px solid #f1f5f9;vertical-align:top;text-align:right;white-space:nowrap;">{st_badge}</td></tr>'
                    )
                    w.writerow([code, title, it.get("_category", ""), it.get("title", ""), it.get("author", ""), it.get("publisher", ""), it.get("year", ""), it.get("isbn", ""), st, it.get("call_number", ""), it.get("koha_url", "")])
                safe_code = re.sub(r"[^A-Za-z0-9_-]+", "_", code)
                attachments.append((f"{safe_code}_bib_opac.csv", buf.getvalue().encode("utf-8-sig")))
                table_html = f'<table style="width:100%;border-collapse:collapse;margin-top:8px;">{"".join(item_rows_html)}</table>'
            else:
                table_html = '<div style="margin-top:8px;padding:8px 10px;background:#f8fafc;border-radius:6px;font-size:12px;color:#64748b;">No bibliography items extracted from this syllabus.</div>'

            cards_html.append(f"""
            <div style="background:#ffffff;border:1px solid #e2e8f0;border-left:4px solid #8b1e24;border-radius:10px;padding:14px 16px;margin-bottom:14px;">
              <div>
                <span style="display:inline-block;background:#fef2f2;color:#8b1e24;border:1px solid #fecaca;font-size:11px;font-weight:700;padding:2px 8px;border-radius:6px;margin-bottom:4px;">{_html.escape(code)}</span>
                <div style="font-size:15px;font-weight:700;color:#0f172a;">{_html.escape(title)}</div>
                <div style="font-size:12px;color:#64748b;margin-top:2px;">{_html.escape(sem)} · Lecturer: <strong>{_html.escape(instr or 'N/A')}</strong></div>
              </div>
              <div style="margin-top:10px;font-size:12px;">
                <span style="background:#f1f5f9;color:#334155;padding:3px 8px;border-radius:6px;margin-right:6px;">Items: <strong>{len(items)}</strong></span>
                <span style="background:#dcfce7;color:#166534;padding:3px 8px;border-radius:6px;margin-right:6px;">Matched: <strong>{m_cnt}</strong></span>
                <span style="background:#fef3c7;color:#92400e;padding:3px 8px;border-radius:6px;margin-right:6px;">Check: <strong>{u_cnt}</strong></span>
                <span style="background:#fee2e2;color:#991b1b;padding:3px 8px;border-radius:6px;">Not Found: <strong>{nf_cnt}</strong></span>
              </div>
              {table_html}
            </div>
            """)

        html_body = f"""<!DOCTYPE html>
    <html><body style="margin:0;padding:0;background:#f4f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;color:#1e293b;">
      <div style="max-width:680px;margin:20px auto;background:#ffffff;border-radius:12px;overflow:hidden;border:1px solid #e2e8f0;box-shadow:0 2px 8px rgba(15,23,42,0.05);">
        <div style="background:#8b1e24;color:#ffffff;padding:18px 22px;">
          <div style="font-size:12px;letter-spacing:0.06em;text-transform:uppercase;opacity:0.9;">Theological Seminary · Library</div>
          <div style="font-size:19px;font-weight:700;margin-top:4px;">Course Bibliography &amp; Koha OPAC Digest</div>
          <div style="font-size:12px;opacity:0.9;margin-top:4px;">{len(rows)} Course(s) · {tot_items} Total Items (Matched: {tot_m} | Check: {tot_u} | Not Found: {tot_nf})</div>
        </div>
        <div style="padding:18px 20px;background:#f8fafc;">
          {"".join(cards_html)}
          <div style="font-size:12px;color:#64748b;margin-top:8px;">
            Detailed OPAC CSV report(s) are attached to this email. Sent from <a href=(_get_site_cfg()["public_base_url"] + "/manage") style="color:#8b1e24;text-decoration:none;font-weight:600;">syllabus.stm.edu.my</a>.
          </div>
        </div>
      </div>
    </body></html>"""

        try:
            import smtplib
            from email.message import EmailMessage

            smtp_host = os.getenv("SMTP_HOST", "").strip()
            smtp_port = int(os.getenv("SMTP_PORT", "587") or 587)
            smtp_user = os.getenv("SMTP_USER", "").strip()
            smtp_pass = os.getenv("SMTP_PASS", "").strip()
            smtp_from = os.getenv("SMTP_FROM", smtp_user or _get_site_cfg()["mail_from"]).strip()
            if not smtp_host:
                return jsonify({"ok": False, "error": "SMTP_HOST 尚未設定。"}), 500

            msg = EmailMessage()
            msg["Subject"] = f"[STM Syllabus] Selected Course Bibliography & OPAC Digest ({len(rows)} course(s))"
            msg["From"] = smtp_from
            msg["To"] = _get_site_cfg()["contact_email"]
            msg["Cc"] = _get_site_cfg()["contact_cc"]
            msg.set_content("\n".join(plain_lines))
            msg.add_alternative(html_body, subtype="html")
            for fname, fbytes in attachments:
                msg.add_attachment(fbytes, maintype="text", subtype="csv", filename=fname)

            if smtp_port == 465:
                with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=20) as s:
                    if smtp_user:
                        s.login(smtp_user, smtp_pass)
                    s.send_message(msg)
            else:
                with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as s:
                    s.starttls()
                    if smtp_user:
                        s.login(smtp_user, smtp_pass)
                    s.send_message(msg)
            return jsonify({"ok": True, "sent_courses": len(rows), "attachments": len(attachments)})
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 500

    def _is_bib_staff():
        return (
            current_role() == "library"
            or session.get("role") == "library"
            or session.get("user_role") in ("superadmin", "admin")
        )

    def _persist_course_bib_cache(course_id: int, req_l: list, asg_l: list, rec_l: list) -> dict:
        import json as _json
        conn = get_db()
        row = conn.execute(
            "SELECT syllabus_stored_name FROM courses WHERE id=?",
            (int(course_id),),
        ).fetchone()
        conn.close()
        if not row or not (row["syllabus_stored_name"] or "").strip():
            return {"saved": False, "error": "Course syllabus file not found."}
        sname = Path(row["syllabus_stored_name"]).name
        cpath = _auto_bib_cache_path(sname)
        combined = []
        counts = {"matched": 0, "uncertain": 0, "not_found": 0}
        for arr, label in (
            (req_l or [], "Required"),
            (asg_l or [], "Assigned / Red-Spot"),
            (rec_l or [], "Recommended"),
        ):
            for it in arr:
                if not isinstance(it, dict) or not str(it.get("title") or "").strip():
                    continue
                clean_it = {k: v for k, v in it.items() if k != "koha_candidates"}
                clean_it["_category"] = label
                st = str(clean_it.get("koha_status") or "not_found").strip().lower()
                if st == "matched":
                    counts["matched"] += 1
                elif st == "uncertain":
                    counts["uncertain"] += 1
                else:
                    counts["not_found"] += 1
                combined.append(clean_it)
        payload = {
            "stored_name": sname,
            "total": len(combined),
            "counts": counts,
            "items": combined[:120],
        }
        lock = getattr(core, "_auto_bib_lock", None)
        if lock is not None:
            with lock:
                cpath.write_text(_json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            cpath.write_text(_json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"saved": True, "total": len(combined), "counts": counts}

    @app.route("/api/bib-save/<int:course_id>", methods=["POST"])
    @require_any_login
    def api_bib_save(course_id):
        if not _is_bib_staff():
            return jsonify({"ok": False, "error": "Library staff access required."}), 403
        payload = request.get_json(silent=True) or {}
        try:
            res = _persist_course_bib_cache(
                course_id,
                payload.get("required") or [],
                payload.get("assigned") or [],
                payload.get("recommended") or [],
            )
            if not res.get("saved"):
                return jsonify({"ok": False, "error": res.get("error") or "Save failed."}), 404
            return jsonify({"ok": True, "total": res["total"], "counts": res["counts"]})
        except Exception as e:
            return jsonify({"ok": False, "error": f"Save cache failed: {e}"}), 500

    @app.route("/api/bib-item/rematch", methods=["POST"])
    @require_any_login
    def api_bib_item_rematch():
        if not _is_bib_staff():
            return jsonify({"ok": False, "error": "Library staff access required."}), 403
        import bib_extract
        payload = request.get_json(silent=True) or {}
        mode = str(payload.get("mode") or "koha_only").strip().lower()
        if mode not in ("koha_only", "ai_and_koha"):
            mode = "koha_only"
        item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
        raw_text = str(payload.get("raw_text") or "").strip()
        try:
            res = bib_extract.reparse_and_match_single(item, mode=mode, raw_text=raw_text)
            updated_item = res["item"]
            saved_info = None
            course_id = payload.get("course_id")
            lists = payload.get("lists")
            cat = str(payload.get("cat") or "").strip()
            idx = payload.get("idx")
            if course_id and isinstance(lists, dict) and cat in ("required", "assigned", "recommended") and isinstance(idx, int):
                target_arr = lists.get(cat)
                if isinstance(target_arr, list) and 0 <= idx < len(target_arr):
                    target_arr[idx] = {k: v for k, v in updated_item.items() if k != "koha_candidates"}
                saved_info = _persist_course_bib_cache(
                    int(course_id),
                    lists.get("required") or [],
                    lists.get("assigned") or [],
                    lists.get("recommended") or [],
                )
            return jsonify({
                "ok": True,
                "item": updated_item,
                "ai_used": res.get("ai_used", False),
                "ai_model": res.get("ai_model", ""),
                "ai_error": res.get("ai_error", ""),
                "saved": bool(saved_info and saved_info.get("saved")),
            })
        except Exception as e:
            return jsonify({"ok": False, "error": f"Single rematch failed: {e}"}), 500

    # ==========================================================
    # Missing Books & Acquisitions Pool (/manage/missing-books)
    # ==========================================================
    def _can_access_missing_pool():
        return (
            current_role() == "library"
            or session.get("role") == "library"
            or session.get("user_role") in ("superadmin", "admin")
        )

    def _now_my_str():
        from datetime import datetime, timezone, timedelta
        return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S")

    def _missing_dedup_key(title: str, author: str = "", isbn: str = "") -> str:
        clean_isbn = re.sub(r"[^0-9Xx]", "", str(isbn or "")).upper()
        if len(clean_isbn) in (10, 13):
            return f"isbn:{clean_isbn}"
        t = re.sub(r"[（(][^）)]*[）)]", " ", str(title or "")).lower()
        t = re.split(r"[:：—–－/|=]", t)[0]
        t = re.sub(r"[^\w\u4e00-\u9fff]+", "", t)[:60]
        au = re.sub(r"[^\w\u4e00-\u9fff]+", "", str(author or "").lower())[:20]
        return f"ta:{t}::{au}"

    def _ensure_missing_pool_tables():
        conn = get_db()
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS missing_books (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                dedup_key TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                author TEXT DEFAULT '',
                publisher TEXT DEFAULT '',
                year TEXT DEFAULT '',
                isbn TEXT DEFAULT '',
                note TEXT DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                staff_note TEXT DEFAULT '',
                koha_call_number TEXT DEFAULT '',
                koha_url TEXT DEFAULT '',
                research_json TEXT DEFAULT '',
                researched_at TEXT DEFAULT '',
                added_by TEXT DEFAULT '',
                created_at TEXT DEFAULT '',
                updated_at TEXT DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS missing_book_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                missing_book_id INTEGER NOT NULL,
                course_id INTEGER NOT NULL,
                course_code TEXT DEFAULT '',
                course_title TEXT DEFAULT '',
                department TEXT DEFAULT '',
                year INTEGER DEFAULT 0,
                semester TEXT DEFAULT '',
                instructor TEXT DEFAULT '',
                category TEXT DEFAULT '',
                created_at TEXT DEFAULT '',
                UNIQUE(missing_book_id, course_id)
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_mbs_book ON missing_book_sources(missing_book_id)")
        conn.commit()
        conn.close()

    def _mark_items_in_pool(items: list):
        _ensure_missing_pool_tables()
        conn = get_db()
        keys = {r["dedup_key"] for r in conn.execute("SELECT dedup_key FROM missing_books").fetchall()}
        conn.close()
        for it in items:
            if isinstance(it, dict):
                dk = _missing_dedup_key(it.get("title", ""), it.get("author", ""), it.get("isbn", ""))
                it["_in_missing_pool"] = dk in keys

    def _to_trad_zh(text: str) -> str:
        s = str(text or "").strip()
        if not s:
            return s
        try:
            import bib_extract
            variants = bib_extract._zh_variants(s)
            if len(variants) >= 2:
                trad_chars = set("體書學國會義經傳論語說讀取買賣網園道華療癒轉場連橋")
                return max(variants, key=lambda v: sum(1 for ch in v if ch in trad_chars))
        except Exception:
            pass
        return s

    def _to_trad_zh(text: str) -> str:
        s = str(text or "").strip()
        if not s:
            return s
        try:
            import bib_extract
            variants = bib_extract._zh_variants(s)
            if len(variants) >= 2:
                trad_chars = set("體書學國會義經傳論語說讀取買賣網園道華療癒轉場連橋")
                return max(variants, key=lambda v: sum(1 for ch in v if ch in trad_chars))
        except Exception:
            pass
        return s

    def _build_lookup_links(title: str, author: str = "", isbn: str = "") -> dict:
        import urllib.parse
        clean_isbn = re.sub(r"[^0-9Xx]", "", str(isbn or "")).upper()
        q_main = clean_isbn if len(clean_isbn) in (10, 13) else " ".join(x for x in [title, author] if x).strip()
        q_title = str(title or "").strip()
        core_title = re.split(r"[:：—–－]", q_title)[0].strip() or q_title
        has_zh = bool(re.search(r"[\u4e00-\u9fff]", q_title))
        zh_q = _to_trad_zh(core_title) if has_zh else ""
        return {
            "has_zh": has_zh,
            "koha": f"{_get_site_cfg()['opac_url']}/cgi-bin/koha/opac-search.pl?q={urllib.parse.quote(q_main)}",
            "amazon": f"https://www.amazon.com/s?k={urllib.parse.quote(q_main)}&i=stripbooks",
            "bookfinder": f"https://www.bookfinder.com/search/?isbn={urllib.parse.quote(clean_isbn)}&title={urllib.parse.quote(q_title)}&author={urllib.parse.quote(author or '')}&mode=basic&st=sr&ac=qr",
            "doab": f"https://directory.doabooks.org/discover?query={urllib.parse.quote(core_title)}",
            "gdtl": "https://libguides.globaldtl.org/home" if not has_zh else "",
            "gdtl_query": q_main if not has_zh else "",
            "canaanland": f"https://www.canaanland.com.my/index.php?route=product/search&search={urllib.parse.quote(core_title)}" if not has_zh else "",
            "logos": f"https://www.logos.com.hk/bf/acms/content.asp?site=logosbf&op=search&type=product&match=partial&field=title&text={urllib.parse.quote(zh_q)}" if has_zh else "",
            "cite": f"https://www.cite.com.my/advanced_search_result.php?keywords={urllib.parse.quote(zh_q)}" if has_zh else "",
            "campus": f"https://shop.campus.org.tw/searchResults.aspx?SearchItem={urllib.parse.quote(zh_q)}" if has_zh else "",
            "bridge": f"https://bridgebooks.my/?s={urllib.parse.quote(zh_q)}&post_type=product" if has_zh else "",
            "zh_query": zh_q,
        }

    @app.route("/api/missing-books/add", methods=["POST"])
    @require_any_login
    def api_missing_books_add():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Library staff access required."}), 403
        _ensure_missing_pool_tables()
        payload = request.get_json(silent=True) or {}
        course_id = payload.get("course_id")
        items = payload.get("items") or []
        if not isinstance(items, list) or not items:
            return jsonify({"ok": False, "error": "No items provided."}), 400

        conn = get_db()
        course_row = None
        if course_id and str(course_id).isdigit():
            course_row = conn.execute(
                "SELECT id, course_code, course_title, department, year, semester, instructor FROM courses WHERE id=?",
                (int(course_id),),
            ).fetchone()

        now_s = _now_my_str()
        actor = str(session.get("username") or session.get("role") or "library")
        added_cnt = 0
        linked_cnt = 0

        for raw_it in items:
            if not isinstance(raw_it, dict):
                continue
            title = re.sub(r"\s+", " ", str(raw_it.get("title") or "")).strip()
            if not title:
                continue
            author = re.sub(r"\s+", " ", str(raw_it.get("author") or "")).strip()
            publisher = re.sub(r"\s+", " ", str(raw_it.get("publisher") or "")).strip()
            year = re.sub(r"\s+", " ", str(raw_it.get("year") or "")).strip()
            isbn = re.sub(r"[^0-9Xx]", "", str(raw_it.get("isbn") or "")).upper()
            note = re.sub(r"\s+", " ", str(raw_it.get("note") or "")).strip()
            staff_note = re.sub(r"\s+", " ", str(raw_it.get("staff_note") or "")).strip()
            cat_lbl = str(raw_it.get("category") or raw_it.get("_category") or "Required").strip()

            dk = _missing_dedup_key(title, author, isbn)
            ex_row = conn.execute("SELECT id FROM missing_books WHERE dedup_key=?", (dk,)).fetchone()
            conn.execute(
                """
                INSERT INTO missing_books
                (dedup_key, title, author, publisher, year, isbn, note, status, staff_note, added_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
                ON CONFLICT(dedup_key) DO UPDATE SET
                    isbn = COALESCE(NULLIF(missing_books.isbn,''), excluded.isbn),
                    publisher = COALESCE(NULLIF(missing_books.publisher,''), excluded.publisher),
                    year = COALESCE(NULLIF(missing_books.year,''), excluded.year),
                    updated_at = excluded.updated_at
                """,
                (dk, title, author, publisher, year, isbn, note, staff_note, actor, now_s, now_s),
            )
            mb_row = conn.execute("SELECT id FROM missing_books WHERE dedup_key=?", (dk,)).fetchone()
            mb_id = int(mb_row["id"])
            if not ex_row:
                added_cnt += 1

            if course_row:
                conn.execute(
                    """
                    INSERT INTO missing_book_sources
                    (missing_book_id, course_id, course_code, course_title, department, year, semester, instructor, category, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(missing_book_id, course_id) DO UPDATE SET
                        category = excluded.category,
                        instructor = excluded.instructor
                    """,
                    (
                        mb_id,
                        int(course_row["id"]),
                        course_row["course_code"] or "",
                        course_row["course_title"] or "",
                        course_row["department"] or "",
                        int(course_row["year"] or 0),
                        course_row["semester"] or "",
                        course_row["instructor"] or "",
                        cat_lbl,
                        now_s,
                    ),
                )
                linked_cnt += 1

        conn.commit()
        conn.close()
        return jsonify({"ok": True, "added": added_cnt, "linked": linked_cnt})

    @app.route("/manage/missing-books")
    @require_any_login
    def manage_missing_books():
        if not _can_access_missing_pool():
            abort(403)
        _ensure_missing_pool_tables()
        from flask import render_template
        DEPT_LABELS = getattr(core, "DEPT_LABELS", {})

        q = (request.args.get("q") or "").strip()
        status_f = (request.args.get("status") or "all").strip().lower()
        year_f = (request.args.get("year") or "").strip()
        dept_f = (request.args.get("dept") or "").strip()
        prio_f = (request.args.get("priority") or "").strip()

        conn = get_db()
        all_rows = conn.execute("SELECT * FROM missing_books ORDER BY updated_at DESC, id DESC").fetchall()
        src_rows = conn.execute("SELECT * FROM missing_book_sources ORDER BY year DESC, semester ASC, course_code ASC").fetchall()
        conn.close()

        src_by_book = {}
        years_set = set()
        for s in src_rows:
            sd = dict(s)
            src_by_book.setdefault(int(sd["missing_book_id"]), []).append(sd)
            if sd.get("year"):
                years_set.add(int(sd["year"]))

        stats = {"total": len(all_rows), "pending": 0, "oa_found": 0, "accepted": 0, "ordered": 0, "cataloged": 0}
        books = []
        q_low = q.lower()

        for r in all_rows:
            bd = dict(r)
            st = (bd.get("status") or "pending").lower()
            if st in stats:
                stats[st] += 1
            srcs = src_by_book.get(int(bd["id"]), [])
            bd["sources"] = srcs
            bd["links"] = _build_lookup_links(bd.get("title", ""), bd.get("author", ""), bd.get("isbn", ""))

            if status_f != "all" and st != status_f:
                continue
            if year_f and not any(str(s.get("year")) == year_f for s in srcs):
                continue
            if dept_f and not any((s.get("department") or "") == dept_f for s in srcs):
                continue
            if prio_f == "required" and not any("required" in (s.get("category") or "").lower() for s in srcs):
                continue
            if prio_f == "multi" and len(srcs) < 2:
                continue
            if q_low:
                hay = " ".join([
                    bd.get("title", ""), bd.get("author", ""), bd.get("isbn", ""),
                    bd.get("publisher", ""), bd.get("staff_note", ""), bd.get("note", ""),
                    " ".join(f"{s.get('course_code','')} {s.get('course_title','')} {s.get('instructor','')}" for s in srcs),
                ]).lower()
                if q_low not in hay:
                    continue
            books.append(bd)

        return render_template(
            "missing_books.html",
            books=books,
            stats=stats,
            years=sorted(years_set, reverse=True),
            dept_labels=DEPT_LABELS,
            q=q,
            status_f=status_f,
            year_f=year_f,
            dept_f=dept_f,
            prio_f=prio_f,
        )

    @app.route("/api/missing-books/<int:book_id>/update", methods=["POST"])
    @require_any_login
    def api_missing_books_update(book_id):
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        _ensure_missing_pool_tables()
        payload = request.get_json(silent=True) or {}
        allowed_st = {"pending", "oa_found", "accepted", "ordered", "cataloged", "declined"}
        conn = get_db()
        row = conn.execute("SELECT * FROM missing_books WHERE id=?", (book_id,)).fetchone()
        if not row:
            conn.close()
            return jsonify({"ok": False, "error": "Record not found"}), 404
        new_st = str(payload.get("status") or row["status"]).strip().lower()
        if new_st not in allowed_st:
            new_st = row["status"]
        new_isbn = re.sub(r"[^0-9Xx]", "", str(payload["isbn"])).upper() if "isbn" in payload else (row["isbn"] or "")
        new_note = str(payload["staff_note"]).strip() if "staff_note" in payload else (row["staff_note"] or "")
        conn.execute(
            "UPDATE missing_books SET status=?, isbn=?, staff_note=?, updated_at=? WHERE id=?",
            (new_st, new_isbn, new_note, _now_my_str(), book_id),
        )
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @app.route("/api/missing-books/<int:book_id>/recheck-koha", methods=["POST"])
    @require_any_login
    def api_missing_books_recheck_koha(book_id):
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        _ensure_missing_pool_tables()
        import bib_extract
        conn = get_db()
        row = conn.execute("SELECT * FROM missing_books WHERE id=?", (book_id,)).fetchone()
        if not row:
            conn.close()
            return jsonify({"ok": False, "error": "Record not found"}), 404
        res = bib_extract._lookup_one({
            "title": row["title"],
            "author": row["author"],
            "isbn": row["isbn"],
            "note": row["note"],
        })
        kst = res.get("koha_status") or "not_found"
        cn = res.get("call_number") or ""
        kurl = res.get("koha_url") or ""
        if kst == "matched":
            conn.execute(
                "UPDATE missing_books SET status='cataloged', koha_call_number=?, koha_url=?, updated_at=? WHERE id=?",
                (cn, kurl, _now_my_str(), book_id),
            )
            conn.commit()
        conn.close()
        return jsonify({"ok": True, "matched": (kst == "matched"), "koha_status": kst, "call_number": cn})

    @app.route("/api/missing-books/<int:book_id>/delete", methods=["POST"])
    @require_any_login
    def api_missing_books_delete(book_id):
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        _ensure_missing_pool_tables()
        conn = get_db()
        conn.execute("DELETE FROM missing_book_sources WHERE missing_book_id=?", (book_id,))
        conn.execute("DELETE FROM missing_books WHERE id=?", (book_id,))
        conn.commit()
        conn.close()
        return jsonify({"ok": True})

    @app.route("/api/missing-books/export-csv")
    @require_any_login
    def api_missing_books_csv():
        if not _can_access_missing_pool():
            abort(403)
        _ensure_missing_pool_tables()
        import csv, io
        from flask import Response
        conn = get_db()
        all_rows = conn.execute("SELECT * FROM missing_books ORDER BY updated_at DESC, id DESC").fetchall()
        src_rows = conn.execute("SELECT * FROM missing_book_sources ORDER BY year DESC, course_code ASC").fetchall()
        conn.close()
        src_by_book = {}
        for s in src_rows:
            src_by_book.setdefault(int(s["missing_book_id"]), []).append(dict(s))
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["ID", "Status", "Title", "Author", "Publisher", "Year", "ISBN", "Cited Count", "Courses & Academic Terms", "Koha Call No", "Acquisitions Note", "Updated At"])
        for r in all_rows:
            srcs = src_by_book.get(int(r["id"]), [])
            c_txt = " | ".join(f"{s.get('year','')} {s.get('semester','')} [{s.get('course_code','')}] {s.get('course_title','')} ({s.get('category','')})" for s in srcs)
            w.writerow([r["id"], r["status"], r["title"], r["author"], r["publisher"], r["year"], r["isbn"], len(srcs), c_txt, r["koha_call_number"], r["staff_note"], r["updated_at"]])
        return Response(
            buf.getvalue().encode("utf-8-sig"),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="stm_missing_books_pool.csv"'},
        )

    @app.route("/api/missing-books/probe-store", methods=["POST"])
    @require_any_login
    def api_missing_books_probe_store():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        import urllib.request, urllib.parse, html as htmllib
        payload = request.get_json(silent=True) or {}
        store = str(payload.get("store") or "").strip().lower()
        url = str(payload.get("url") or "").strip()
        query = str(payload.get("query") or "").strip()
        if not url.startswith("https://"):
            return jsonify({"ok": False, "error": "Invalid URL"}), 400

        if store == "oa_direct":
            import json as jsonlib
            import ssl
            ssl_ctx = ssl.create_default_context()
            hits = []
            iframe_url = ""
            embeddable = False
            note = ""
            target_u = str(url or "").strip()

            def _get_json_oa(u: str):
                req = urllib.request.Request(
                    u,
                    headers={"User-Agent": "STMSyllabusPortal/1.0 (library@stm.edu.my)", "Accept": "application/json"},
                )
                try:
                    with urllib.request.urlopen(req, timeout=4.5, context=ssl_ctx) as resp:
                        return jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
                except ssl.SSLError:
                    with urllib.request.urlopen(req, timeout=4.5, context=ssl._create_unverified_context()) as resp:
                        return jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))

            # Case A: Open Library Work or Edition URL (JSON API — no HTML CAPTCHA)
            m_ol = re.search(r'openlibrary\.org/(works|books)/(OL[0-9]+[WM])', target_u, re.I)
            if m_ol:
                kind = m_ol.group(1).lower()
                olid = m_ol.group(2).upper()
                try:
                    if kind == "works":
                        wdata = _get_json_oa(f"https://openlibrary.org/works/{olid}.json")
                        wtitle = str(wdata.get("title") or olid).strip()
                        desc_raw = wdata.get("description")
                        desc_txt = desc_raw.get("value") if isinstance(desc_raw, dict) else str(desc_raw or "")
                        desc_short = re.sub(r"\s+", " ", desc_txt).strip()[:200]
                        is_match = _is_verified_book_match(query, "", wtitle, "")
                        status_tag = (
                            "✅ Title Matches Syllabus Book"
                            if is_match
                            else "⚠️ WARNING: Title Does NOT Match Syllabus Book! Click '✗ Reject OA (Pending)' above."
                        )
                        note = f"{status_tag} — Open Library Record: 「{wtitle}」" + (f" ({desc_short}...)" if desc_short else "")
                        hits.append({"title": f"Open Library Work: {wtitle} ({olid})", "url": f"https://openlibrary.org/works/{olid}"})
                        edata = _get_json_oa(f"https://openlibrary.org/works/{olid}/editions.json?limit=12")
                        for ent in (edata.get("entries") or []):
                            ekey = str(ent.get("key") or "").strip()
                            etitle = str(ent.get("title") or wtitle).strip()
                            pubs = ", ".join((ent.get("publishers") or [])[:1])
                            pdate = str(ent.get("publish_date") or "").strip()
                            ocaid = str(ent.get("ocaid") or "").strip()
                            if not ocaid and isinstance(ent.get("ia"), list) and ent["ia"]:
                                ocaid = str(ent["ia"][0] or "").strip()
                            meta_lbl = " · ".join(x for x in [pubs, pdate, ("Internet Archive Scan" if ocaid else "Catalog Record")] if x)
                            if ocaid:
                                hits.append({
                                    "title": f"📖 {etitle}" + (f" ({meta_lbl})" if meta_lbl else ""),
                                    "url": f"https://archive.org/details/{urllib.parse.quote(ocaid)}",
                                })
                            elif ekey:
                                hits.append({
                                    "title": f"{etitle}" + (f" ({meta_lbl})" if meta_lbl else ""),
                                    "url": f"https://openlibrary.org{ekey}",
                                })
                    else:
                        bdata = _get_json_oa(f"https://openlibrary.org/books/{olid}.json")
                        btitle = str(bdata.get("title") or olid).strip()
                        pubs = ", ".join((bdata.get("publishers") or [])[:1])
                        pdate = str(bdata.get("publish_date") or "").strip()
                        ocaid = str(bdata.get("ocaid") or "").strip()
                        is_match = _is_verified_book_match(query, "", btitle, "")
                        status_tag = (
                            "✅ Title Matches Syllabus Book"
                            if is_match
                            else "⚠️ WARNING: Title Does NOT Match Syllabus Book! Click '✗ Reject OA (Pending)' above."
                        )
                        note = f"{status_tag} — Edition: 「{btitle}」 ({pubs} {pdate})"
                        if ocaid:
                            hits.append({"title": f"📖 Internet Archive Scan: {btitle}", "url": f"https://archive.org/details/{urllib.parse.quote(ocaid)}"})
                        hits.append({"title": f"Open Library Edition: {btitle} ({olid})", "url": f"https://openlibrary.org/books/{olid}"})
                except Exception as e:
                    note = f"Open Library metadata notice: {e}"

                return jsonify({
                    "ok": True,
                    "store": store,
                    "url": target_u,
                    "iframe_url": "",
                    "query": query,
                    "embeddable": False,
                    "hits": hits[:10],
                    "note": note,
                })

            # Case B: Internet Archive item URL -> use /metadata/{identifier} JSON API (never triggers Human Verification!)
            m_ia = re.search(r'archive\.org/(?:details|embed)/([^/?#]+)', target_u, re.I)
            if m_ia:
                ia_id = urllib.parse.unquote(m_ia.group(1)).strip()
                try:
                    mdata = _get_json_oa(f"https://archive.org/metadata/{urllib.parse.quote(ia_id)}")
                    md = mdata.get("metadata") or {}
                    ia_title = md.get("title")
                    if isinstance(ia_title, list):
                        ia_title = ia_title[0] if ia_title else ia_id
                    ia_title = str(ia_title or ia_id).strip()
                    ia_creator = md.get("creator")
                    if isinstance(ia_creator, list):
                        ia_creator = ", ".join(str(x) for x in ia_creator[:2])
                    ia_creator = str(ia_creator or "").strip()
                    ia_pub = str(md.get("publisher") or "").strip()
                    ia_date = str(md.get("date") or md.get("year") or "").strip()
                    restricted = str(md.get("access-restricted-item") or "").lower() == "true"
                    access_lbl = "Controlled Digital Lending (1-hr Borrow)" if restricted else "Public / Open Access Full-Text"
                    is_match = _is_verified_book_match(query, "", ia_title, ia_creator)
                    status_tag = (
                        "✅ Title Matches Syllabus Book"
                        if is_match
                        else "⚠️ WARNING: Title Does NOT Match Syllabus Book! Click '✗ Reject OA (Pending)' above."
                    )
                    meta_line = " · ".join(x for x in [ia_creator, ia_pub, ia_date, access_lbl] if x)
                    note = f"{status_tag} — Internet Archive Item: 「{ia_title}」" + (f" ({meta_line})" if meta_line else "")
                    hits.append({"title": f"Internet Archive Record: {ia_title} ({access_lbl})", "url": f"https://archive.org/details/{urllib.parse.quote(ia_id)}"})
                    for fobj in (mdata.get("files") or []):
                        fname = str(fobj.get("name") or "")
                        ffmt = str(fobj.get("format") or "")
                        if fname.lower().endswith(".pdf") and "encrypted" not in ffmt.lower():
                            dl_url = f"https://archive.org/download/{urllib.parse.quote(ia_id)}/{urllib.parse.quote(fname)}"
                            hits.append({"title": f"📄 Direct PDF ({ffmt or 'PDF'}): {fname}", "url": dl_url})
                            break
                except Exception as e:
                    note = f"Internet Archive metadata notice: {e}"
                    hits.append({"title": f"Internet Archive Item: {ia_id}", "url": target_u})

                return jsonify({
                    "ok": True,
                    "store": store,
                    "url": target_u,
                    "iframe_url": "",
                    "query": query,
                    "embeddable": False,
                    "hits": hits[:8],
                    "note": note,
                })

            # Case C: DOAB / OAPEN / General OA URL
            try:
                req = urllib.request.Request(
                    target_u,
                    headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
                        "Accept-Language": "en-US,en;q=0.9,zh-TW;q=0.8",
                    },
                )
                with urllib.request.urlopen(req, timeout=4.5, context=ssl_ctx) as resp:
                    xfo = (resp.headers.get("X-Frame-Options") or "").strip()
                    csp = (resp.headers.get("Content-Security-Policy") or "").lower()
                    if not xfo and "frame-ancestors" not in csp:
                        embeddable = True
                        iframe_url = target_u
                    raw_html = resp.read(240000).decode(resp.headers.get_content_charset() or "utf-8", errors="ignore")
                m_t = re.search(r"<title[^>]*>(.*?)</title>", raw_html, re.I | re.S)
                page_title = re.sub(r"\s+", " ", htmllib.unescape(m_t.group(1))).strip() if m_t else target_u
                hits.append({"title": page_title or target_u, "url": target_u})
                for m_pdf in re.finditer(r'<a\b[^>]*href=["\']([^"\']+\.pdf(?:\?[^"\']*)?|[^"\']*/bitstream/[^"\']+)["\'][^>]*>(.*?)</a>', raw_html, re.I | re.S):
                    pdf_u = urllib.parse.urljoin(target_u, htmllib.unescape(m_pdf.group(1)).strip())
                    pdf_lbl = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", htmllib.unescape(m_pdf.group(2)))).strip() or "Full-Text PDF Download"
                    hits.append({"title": f"📄 {pdf_lbl}", "url": pdf_u})
                    if len(hits) >= 6:
                        break
            except Exception as e:
                if not hits:
                    hits.append({"title": target_u, "url": target_u})
                note = f"Preview notice: {e}"

            if not note:
                note = (
                    "Live OA / E-Book preview loaded below inside the drawer."
                    if embeddable
                    else "Verify the bibliographic metadata & full-text links above, or click Reuse Single Window in the top-right bar."
                )
            return jsonify({
                "ok": True,
                "store": store,
                "url": target_u,
                "iframe_url": iframe_url,
                "query": query,
                "embeddable": embeddable,
                "hits": hits[:8],
                "note": note,
            })

        if store == "gdtl":
            core_q = re.split(r"[:：—–－]", query)[0].strip() or query
            form_spec = None
            try:
                req = urllib.request.Request(
                    "https://libguides.globaldtl.org/home",
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0 Safari/537.36"},
                )
                with urllib.request.urlopen(req, timeout=4.5) as resp:
                    g_html = resp.read(250000).decode("utf-8", errors="ignore")
                for fm in re.finditer(r'<form\b([^>]*)>(.*?)</form>', g_html, re.I | re.S):
                    f_attrs, f_inner = fm.group(1), fm.group(2)
                    if "gldtl" in f_inner.lower() or "discovery" in f_inner.lower() or "ebsco" in f_attrs.lower() or "bquery" in f_inner.lower():
                        act_m = re.search(r'\baction=["\']([^"\']+)["\']', f_attrs, re.I)
                        meth_m = re.search(r'\bmethod=["\']([^"\']+)["\']', f_attrs, re.I)
                        action_url = urllib.parse.urljoin("https://libguides.globaldtl.org/home", htmllib.unescape(act_m.group(1))) if act_m else ""
                        method_str = (meth_m.group(1).upper() if meth_m else "GET")
                        fields = []
                        query_field_set = False
                        for inp in re.finditer(r'<input\b([^>]+)>', f_inner, re.I):
                            ia = inp.group(1)
                            nm_m = re.search(r'\bname=["\']([^"\']+)["\']', ia, re.I)
                            if not nm_m:
                                continue
                            nm = htmllib.unescape(nm_m.group(1))
                            tp_m = re.search(r'\btype=["\']([^"\']+)["\']', ia, re.I)
                            tp = (tp_m.group(1).lower() if tp_m else "text")
                            vl_m = re.search(r'\bvalue=["\']([^"\']*)["\']', ia, re.I)
                            vl = htmllib.unescape(vl_m.group(1)) if vl_m else ""
                            if tp in ("text", "search") and not query_field_set:
                                fields.append({"name": nm, "value": core_q})
                                query_field_set = True
                            elif tp == "hidden":
                                fields.append({"name": nm, "value": vl})
                        if action_url and query_field_set:
                            form_spec = {"action": action_url, "method": method_str, "fields": fields}
                            break
            except Exception:
                pass

            return jsonify({
                "ok": True,
                "store": store,
                "url": url,
                "query": core_q,
                "embeddable": True,
                "form_spec": form_spec,
                "hits": [],
                "note": (
                    f"Auto-submitting '{core_q}' to Global DTL Discovery below (also copied to clipboard)."
                    if form_spec
                    else "GDTL portal loaded below. Title has been copied to clipboard — paste (Ctrl+V) into Search GLDTL discovery."
                ),
            })

        if store == "doab":
            import json as jsonlib
            core_q = re.split(r"[:：—–－]", query)[0].strip() or query
            hits = []
            seen_u = set()

            try:
                oa_api = (
                    f"https://api.openalex.org/works?search={urllib.parse.quote(core_q)}"
                    f"&filter=type:book,is_oa:true&per-page=12"
                    f"&select=id,title,publication_year,best_oa_location,primary_location"
                )
                req = urllib.request.Request(
                    oa_api,
                    headers={"User-Agent": "mailto:library@stm.edu.my", "Accept": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
                for w in (data.get("results") or []):
                    t = str(w.get("title") or "").strip()
                    yr = str(w.get("publication_year") or "")
                    boa = w.get("best_oa_location") or {}
                    ploc = w.get("primary_location") or {}
                    src_name = ((boa.get("source") or {}).get("display_name") or (ploc.get("source") or {}).get("display_name") or "Open Access").strip()
                    link = str(boa.get("pdf_url") or boa.get("landing_page_url") or ploc.get("landing_page_url") or "").strip()
                    if t and link and link not in seen_u:
                        seen_u.add(link)
                        tag = " [PDF]" if boa.get("pdf_url") else ""
                        hits.append({"title": f"{t} ({src_name}, {yr}){tag}", "url": link})
            except Exception:
                pass

            if len(hits) < 8:
                try:
                    ol_api = f"https://openlibrary.org/search.json?q={urllib.parse.quote(core_q)}&limit=6&fields=key,title,author_name,first_publish_year,ebook_access"
                    req = urllib.request.Request(ol_api, headers={"User-Agent": "STMSyllabusPortal/1.0 (library@stm.edu.my)"})
                    with urllib.request.urlopen(req, timeout=4.5) as resp:
                        odata = jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
                    for d in (odata.get("docs") or []):
                        eb = str(d.get("ebook_access") or "")
                        if eb in ("public", "borrowable") and d.get("key"):
                            link = f"https://openlibrary.org{d['key']}"
                            if link not in seen_u:
                                seen_u.add(link)
                                hits.append({"title": f"{d.get('title', '')} (Open Library - {eb})", "url": link})
                except Exception:
                    pass

            note_msg = (
                f"Found {len(hits)} verified Open Access / E-Book record(s) across OpenAlex (DOAB/OAPEN) & Open Library:"
                if hits
                else f"No Open Access book matched '{core_q}' in OpenAlex / DOAB / Open Library."
            )
            return jsonify({
                "ok": True,
                "store": store,
                "url": f"https://openalex.org/works?page=1&filter=type:book,is_oa:true,default.search:{urllib.parse.quote(core_q)}",
                "query": core_q,
                "embeddable": False,
                "hits": hits,
                "note": note_msg,
            })

        if store == "koha":
            import bib_extract
            hits = []
            try:
                res = bib_extract._lookup_one({"title": query, "author": "", "isbn": ""})
                cands = res.get("candidates") or []
                if res.get("koha_status") == "matched" and res.get("koha_url"):
                    cn = res.get("call_number") or ""
                    hits.append({
                        "title": f"{res.get('matched_title') or query}" + (f" [Call No: {cn}]" if cn else ""),
                        "url": res["koha_url"],
                    })
                for c in cands[:10]:
                    ct = str(c.get("title") or "").strip()
                    cu = str(c.get("url") or "").strip()
                    ccn = str(c.get("call_number") or "").strip()
                    cst = str(c.get("status") or "").strip()
                    if ct and cu:
                        suffix = " — ".join(x for x in [ccn, cst] if x)
                        hits.append({"title": ct + (f" ({suffix})" if suffix else ""), "url": cu})
            except Exception as e:
                return jsonify({"ok": True, "store": store, "url": url, "query": query, "embeddable": False, "hits": [], "note": f"Koha check notice: {e}"})
            note_k = (
                f"Found {len(hits)} matching record(s) in STM Koha OPAC:"
                if hits
                else f"No matching record found in STM Koha OPAC for '{query}'."
            )
            return jsonify({"ok": True, "store": store, "url": url, "query": query, "embeddable": False, "hits": hits, "note": note_k})

        if store in ("amazon", "bookfinder"):
            import json as jsonlib
            core_q = re.split(r"[:：—–－]", query)[0].strip() or query
            editions = []
            seen_keys = set()

            # Primary source: Open Library Search API (reliable, zero 429 blocks)
            try:
                ol_u = (
                    f"https://openlibrary.org/search.json?q={urllib.parse.quote(core_q)}"
                    f"&limit=8&fields=key,title,author_name,publisher,first_publish_year,isbn"
                )
                req = urllib.request.Request(ol_u, headers={"User-Agent": "STMSyllabusPortal/1.0 (library@stm.edu.my)"})
                with urllib.request.urlopen(req, timeout=4.5) as resp:
                    odata = jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
                for doc in (odata.get("docs") or []):
                    t = str(doc.get("title") or "").strip()
                    if not t:
                        continue
                    aus = ", ".join((doc.get("author_name") or [])[:2])
                    pubs = ", ".join((doc.get("publisher") or [])[:2])
                    yr = str(doc.get("first_publish_year") or "")
                    isbns = [re.sub(r"[^0-9Xx]", "", str(x)).upper() for x in (doc.get("isbn") or [])]
                    isbn13 = next((x for x in isbns if len(x) == 13), "")
                    isbn10 = next((x for x in isbns if len(x) == 10), "")
                    best_isbn = isbn13 or isbn10
                    dedup_k = best_isbn or f"{t.lower()}::{aus.lower()}"
                    if dedup_k in seen_keys:
                        continue
                    seen_keys.add(dedup_k)
                    q_s = best_isbn or f"{t} {aus}".strip()
                    editions.append({
                        "title": t,
                        "author": aus,
                        "publisher": pubs,
                        "year": yr,
                        "isbn": best_isbn,
                        "amazon_url": f"https://www.amazon.com/s?k={urllib.parse.quote(q_s)}&i=stripbooks",
                        "bookfinder_url": f"https://www.bookfinder.com/search/?isbn={urllib.parse.quote(best_isbn)}&title={urllib.parse.quote(t)}&author={urllib.parse.quote(aus)}&mode=basic&st=sr&ac=qr",
                    })
            except Exception:
                pass

            # Secondary source: Google Books API fallback/supplement
            if len(editions) < 5:
                try:
                    g_u = f"https://www.googleapis.com/books/v1/volumes?q={urllib.parse.quote(core_q)}&maxResults=6"
                    req = urllib.request.Request(g_u, headers={"User-Agent": "STMSyllabusPortal/1.0"})
                    with urllib.request.urlopen(req, timeout=7) as resp:
                        gdata = jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
                    for it in (gdata.get("items") or []):
                        vi = it.get("volumeInfo") or {}
                        t = str(vi.get("title") or "").strip()
                        if not t:
                            continue
                        aus = ", ".join((vi.get("authors") or [])[:2])
                        pub = str(vi.get("publisher") or "").strip()
                        yr = str(vi.get("publishedDate") or "")[:4]
                        best_isbn = ""
                        for ident in (vi.get("industryIdentifiers") or []):
                            if ident.get("type") == "ISBN_13":
                                best_isbn = re.sub(r"[^0-9Xx]", "", str(ident.get("identifier") or ""))
                                break
                        dedup_k = best_isbn or f"{t.lower()}::{aus.lower()}"
                        if dedup_k in seen_keys:
                            continue
                        seen_keys.add(dedup_k)
                        q_s = best_isbn or f"{t} {aus}".strip()
                        editions.append({
                            "title": t,
                            "author": aus,
                            "publisher": pub,
                            "year": yr,
                            "isbn": best_isbn,
                            "amazon_url": f"https://www.amazon.com/s?k={urllib.parse.quote(q_s)}&i=stripbooks",
                            "bookfinder_url": f"https://www.bookfinder.com/search/?isbn={urllib.parse.quote(best_isbn)}&title={urllib.parse.quote(t)}&author={urllib.parse.quote(aus)}&mode=basic&st=sr&ac=qr",
                        })
                except Exception:
                    pass

            return jsonify({
                "ok": True,
                "store": store,
                "url": url,
                "query": core_q,
                "embeddable": False,
                "editions": editions,
                "hits": [],
                "note": (
                    f"Found {len(editions)} verified edition(s) for '{core_q}' — fill ISBN directly into this row or open in single window:"
                    if editions
                    else f"No edition metadata returned for '{core_q}'. Click Reuse Single Window in the top bar to search directly."
                ),
            })

        embeddable = False
        hits = []
        note = ""
        nav_noise = {
            "login", "登入", "註冊", "購物車", "cart", "home", "首頁", "聯絡", "privacy", "terms",
            "cookie", "facebook", "instagram", "products", "books", "search", "bibles", "academic",
            "all categories", "gift vouchers", "my account", "newsletter", "contact us", "about us",
        }
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
                    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
                },
            )
            with urllib.request.urlopen(req, timeout=4.5) as resp:
                raw_bytes = resp.read(280000)
                xfo = (resp.headers.get("X-Frame-Options") or "").strip()
                csp = (resp.headers.get("Content-Security-Policy") or "").lower()
                if not xfo and "frame-ancestors" not in csp and store in ("canaanland", "logos", "cite", "campus", "bridge"):
                    embeddable = True
                charset = resp.headers.get_content_charset() or "utf-8"
                page_html = raw_bytes.decode(charset, errors="ignore")

            seen_hrefs = set()
            for m in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', page_html, re.I | re.S):
                href = htmllib.unescape(m.group(1)).strip()
                txt = re.sub(r"<[^>]+>", " ", m.group(2))
                txt = re.sub(r"\s+", " ", htmllib.unescape(txt)).strip()
                if len(txt) < 4 or len(txt) > 140 or txt.lower() in nav_noise:
                    continue
                if any(skip in txt.lower() for skip in ("login", "登入", "註冊", "購物車", "privacy", "terms", "cookie", "facebook", "instagram")):
                    continue
                full_href = urllib.parse.urljoin(url, href)
                if full_href in seen_hrefs:
                    continue
                if any(k in full_href.lower() for k in ("product_id=", "/product/", "op=show", "book_id=", "detail")):
                    seen_hrefs.add(full_href)
                    hits.append({"title": txt, "url": full_href})
                if len(hits) >= 12:
                    break
            detected_isbns = _extract_valid_isbns(page_html)[:6]
            if not hits:
                note = "Browse the live bookstore frame below or click Reuse Single Window in the top bar."
        except Exception as e:
            note = f"Store preview fetch notice: {e}"

        return jsonify({
            "ok": True,
            "store": store,
            "url": url,
            "query": query,
            "embeddable": embeddable,
            "hits": hits,
            "detected_isbns": locals().get("detected_isbns", []),
            "note": note,
        })

    @app.route("/api/missing-books/version", methods=["GET"])
    @require_any_login
    def api_missing_books_version():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        conn = get_db()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(MAX(id), 0) AS max_id, COALESCE(MAX(updated_at), '') AS max_ts FROM missing_books"
            ).fetchone()
            ver = f"{row['cnt']}:{row['max_id']}:{row['max_ts']}"
        except Exception:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(MAX(id), 0) AS max_id FROM missing_books"
            ).fetchone()
            ver = f"{row['cnt']}:{row['max_id']}"
        finally:
            conn.close()
        return jsonify({"ok": True, "version": ver})


    _OA_STOP_WORDS = {
        "the", "a", "an", "of", "to", "in", "for", "and", "or", "on", "with", "from",
        "by", "as", "at", "into", "through", "volume", "vol", "edition", "ed", "eds",
        "book", "study", "introduction", "new", "christian", "theology"
    }

    def _oa_norm_tokens(s: str) -> set:
        cleaned = re.sub(r"[^\w\u4e00-\u9fff]+", " ", str(s or "").lower())
        return {t for t in cleaned.split() if len(t) >= 2 and t not in _OA_STOP_WORDS}

    def _is_verified_book_match(req_title: str, req_author: str, cand_title: str, cand_authors: str = "") -> bool:
        req_core = re.split(r"[:：—–－]", str(req_title or ""))[0].strip()
        cand_core = re.split(r"[:：—–－]", str(cand_title or ""))[0].strip()
        t_req = _oa_norm_tokens(req_core) or _oa_norm_tokens(req_title)
        t_cand = _oa_norm_tokens(cand_core) or _oa_norm_tokens(cand_title)
        if not t_req or not t_cand:
            return False
        overlap = len(t_req & t_cand) / max(1, len(t_req))
        if overlap < 0.65:
            return False
        au_req = _oa_norm_tokens(re.sub(r"\(eds?\.?\)", "", str(req_author or ""), flags=re.I))
        au_cand = _oa_norm_tokens(str(cand_authors or ""))
        if au_req and au_cand and not (au_req & au_cand):
            return False
        return True

    def _mb_norm_text(s: str) -> str:
        t = re.sub(r"[《》〈〉「」『』()（）\[\]【】:：;；,，.。!！?？'\"\-—–_/\\]+", " ", str(s or "").lower())
        return re.sub(r"\s+", " ", t).strip()

    def _mb_title_match_ok(query_title: str, cand_title: str, query_author: str = "", cand_authors: str = "") -> bool:
        qt = _mb_norm_text(re.split(r"[:：—–－=]", str(query_title or ""))[0])
        ct = _mb_norm_text(re.split(r"[:：—–－=]", str(cand_title or ""))[0])
        if not qt or not ct:
            return False
        if qt == ct or (len(qt) >= 8 and qt in ct) or (len(ct) >= 8 and ct in qt):
            sim = 0.90
        else:
            has_cjk = bool(re.search(r"[\u4e00-\u9fff]", qt + ct))
            if has_cjk:
                q_chars = set(re.findall(r"[\u4e00-\u9fff]", qt))
                c_chars = set(re.findall(r"[\u4e00-\u9fff]", ct))
                if not q_chars or not c_chars:
                    return False
                sim = len(q_chars & c_chars) / max(len(q_chars), len(c_chars))
            else:
                stop = {"the", "a", "an", "of", "and", "in", "on", "to", "for", "with", "by", "from", "studies", "introduction", "history"}
                qw = {w for w in qt.split() if len(w) > 2 and w not in stop}
                cw = {w for w in ct.split() if len(w) > 2 and w not in stop}
                if not qw or not cw:
                    return False
                sim = len(qw & cw) / max(len(qw), len(cw))
        if sim < 0.72:
            return False
        au = _mb_norm_text(re.sub(r"\(eds?\.?\)", "", str(query_author or ""), flags=re.I))
        ca = _mb_norm_text(cand_authors)
        if au and ca:
            au_tokens = [w for w in au.split() if len(w) >= 2]
            if au_tokens and not any(tok in ca for tok in au_tokens[:3]):
                return sim >= 0.92
        return True

    def _query_free_book_apis(title: str, author: str = "", isbn: str = "", timeout: float = 3.5) -> dict:
        import concurrent.futures, json as jsonlib
        clean_title = re.sub(r"[《》\[\]()（）]", " ", str(title or "")).strip()
        clean_title = re.sub(r"\s+", " ", clean_title)
        short_title = re.split(r"[:：—–－]", clean_title)[0].strip() or clean_title
        au_first = re.split(r"[,，;/\s]+", str(author or "").strip())[0] if author else ""
        q_str = f"{short_title} {au_first}".strip()

        out = {
            "isbn": _norm_valid_isbn(isbn),
            "oa_url": "",
            "oa_source": "",
            "oa_title": "",
            "edition_note": "",
            "sources_checked": ["Open Library", "OpenAlex OA", "Crossref"],
        }
        hdr = {"User-Agent": "STMSyllabusPortal/1.0 (library@stm.edu.my)", "Accept": "application/json"}

        def _fetch_ol():
            res = {}
            ol_q = urllib.parse.quote(q_str or clean_title)
            ol_url = f"https://openlibrary.org/search.json?q={ol_q}&fields=key,title,author_name,publisher,first_publish_year,isbn,ebook_access,ia&limit=4"
            req = urllib.request.Request(ol_url, headers=hdr)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
            for doc in (data.get("docs") or []):
                cand_t = str(doc.get("title") or "").strip()
                if not _title_similar(short_title, cand_t):
                    continue
                if not res.get("isbn"):
                    for raw_i in (doc.get("isbn") or []):
                        ni = _norm_valid_isbn(raw_i)
                        if ni:
                            res["isbn"] = ni
                            break
                ia_list = doc.get("ia") or []
                if doc.get("ebook_access") == "public" and ia_list:
                    res["oa_url"] = f"https://archive.org/details/{ia_list[0]}"
                    res["oa_source"] = "Open Library / Internet Archive (Public Domain)"
                    res["oa_title"] = cand_t
                pub = ", ".join((doc.get("publisher") or [])[:1])
                yr = str(doc.get("first_publish_year") or "")
                if pub or yr:
                    res["edition_note"] = f"Open Library: {cand_t} ({pub} {yr})".strip()
                break
            return res

        def _fetch_oa():
            res = {}
            oa_q = urllib.parse.quote(short_title)
            oa_url = f"https://api.openalex.org/works?filter=type:book,open_access.is_oa:true&search={oa_q}&per-page=3"
            req = urllib.request.Request(oa_url, headers=hdr)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
            for w in (data.get("results") or []):
                cand_t = str(w.get("title") or "").strip()
                if not _title_similar(short_title, cand_t):
                    continue
                oa_info = w.get("open_access") or {}
                best_loc = w.get("best_oa_location") or {}
                link = oa_info.get("oa_url") or best_loc.get("landing_page_url") or best_loc.get("pdf_url") or ""
                if link:
                    res["oa_url"] = link
                    res["oa_source"] = "OpenAlex / DOAB Open Access Book"
                    res["oa_title"] = cand_t
                    break
            return res

        def _fetch_cr():
            res = {}
            cr_q = urllib.parse.quote(q_str or short_title)
            cr_url = f"https://api.crossref.org/works?query.bibliographic={cr_q}&filter=type:monograph,type:edited-book&rows=3"
            req = urllib.request.Request(cr_url, headers=hdr)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
            for it in ((data.get("message") or {}).get("items") or []):
                cand_t = " ".join(it.get("title") or []).strip()
                if not _title_similar(short_title, cand_t):
                    continue
                for raw_i in (it.get("ISBN") or []):
                    ni = _norm_valid_isbn(raw_i)
                    if ni:
                        res["isbn"] = ni
                        break
                if res.get("isbn"):
                    break
            return res

        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
            for fut in (ex.submit(_fetch_ol), ex.submit(_fetch_oa), ex.submit(_fetch_cr)):
                try:
                    part = fut.result(timeout=timeout + 0.5) or {}
                    if not out["isbn"] and part.get("isbn"):
                        out["isbn"] = part["isbn"]
                    if not out["oa_url"] and part.get("oa_url"):
                        out["oa_url"] = part["oa_url"]
                        out["oa_source"] = part.get("oa_source", "")
                        out["oa_title"] = part.get("oa_title", "")
                    if not out["edition_note"] and part.get("edition_note"):
                        out["edition_note"] = part.get("edition_note", "")
                except Exception:
                    pass

        return out

    @app.route("/api/missing-books/batch-free-check", methods=["POST"])
    @require_any_login
    def api_missing_books_batch_free_check():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        import concurrent.futures
        conn = get_db()
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(missing_books)").fetchall()}
            note_col = "notes" if "notes" in cols else ("note" if "note" in cols else None)
            sel_fields = ["id", "title", "author", "isbn", "status"] + ([note_col] if note_col else [])
            rows = conn.execute(
                f"SELECT {', '.join(sel_fields)} FROM missing_books "
                "WHERE LOWER(COALESCE(TRIM(status), 'pending')) = 'pending' "
                "ORDER BY id ASC LIMIT 30"
            ).fetchall()
            items = [dict(r) for r in rows]
            if not items:
                return jsonify({"ok": True, "checked": 0, "oa_found": 0, "isbn_filled": 0})

            results_map = {}
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                futs = {
                    ex.submit(_query_free_book_apis, it["title"], it.get("author") or "", it.get("isbn") or ""): it["id"]
                    for it in items
                }
                for fut in concurrent.futures.as_completed(futs, timeout=22):
                    bid = futs[fut]
                    try:
                        results_map[bid] = fut.result(timeout=1)
                    except Exception:
                        pass

            checked = len(items)
            oa_found = 0
            isbn_filled = 0
            for it in items:
                res = results_map.get(it["id"])
                if not res:
                    continue
                updates = []
                params = []
                if res.get("isbn") and not (it.get("isbn") or "").strip():
                    updates.append("isbn = ?")
                    params.append(res["isbn"])
                    isbn_filled += 1
                if res.get("oa_url"):
                    oa_found += 1
                    updates.append("status = ?")
                    params.append("oa_found")
                    if "oa_url" in cols:
                        updates.append("oa_url = ?")
                        params.append(res["oa_url"])
                    if note_col:
                        existing_notes = str(it.get(note_col) or "").strip()
                        add_note = f"[{res['oa_source']}] {res['oa_url']}"
                        if add_note not in existing_notes:
                            updates.append(f"{note_col} = ?")
                            params.append((existing_notes + " | " + add_note).strip(" |"))
                if updates:
                    if "updated_at" in cols:
                        updates.append("updated_at = CURRENT_TIMESTAMP")
                    params.append(it["id"])
                    conn.execute(f"UPDATE missing_books SET {', '.join(updates)} WHERE id = ?", params)
            conn.commit()
            return jsonify({"ok": True, "checked": checked, "oa_found": oa_found, "isbn_filled": isbn_filled})
        finally:
            conn.close()

    def _ensure_mb_ai_cache_col(conn):
        cols = {r[1] for r in conn.execute("PRAGMA table_info(missing_books)").fetchall()}
        if "ai_brief_json" not in cols:
            conn.execute("ALTER TABLE missing_books ADD COLUMN ai_brief_json TEXT")
            conn.commit()
            cols.add("ai_brief_json")
        acq_col = "notes" if "notes" in cols else ("acq_notes" if "acq_notes" in cols else ("note" if "note" in cols else None))
        return cols, acq_col

    @app.route("/api/missing-books/ai-research", methods=["POST"])
    @require_any_login
    def api_missing_books_ai_research():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        import json as jsonlib
        data = request.get_json(silent=True) or {}
        book_id = data.get("id")
        force_refresh = bool(data.get("force_refresh"))
        if not book_id:
            return jsonify({"ok": False, "error": "Missing book id"}), 400

        conn = get_db()
        try:
            cols, acq_col = _ensure_mb_ai_cache_col(conn)
            row = conn.execute("SELECT * FROM missing_books WHERE id = ?", (book_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "Book not found"}), 404
            b = dict(row)

            # 1) 默认优先读取 SQLite 永久缓存，不消耗任何 AI 流量
            if not force_refresh:
                raw_cache = str(b.get("ai_brief_json") or "").strip()
                if raw_cache:
                    try:
                        cached_obj = jsonlib.loads(raw_cache)
                        an_txt = str(cached_obj.get("analysis") or "")
                        if cached_obj.get("ok") and an_txt and "timed out" not in an_txt.lower() and "api notice" not in an_txt.lower():
                            cached_obj["cached"] = True
                            cached_obj["id"] = int(book_id)
                            return jsonify(cached_obj)
                    except Exception:
                        pass

                # 2) 若旧数据尚未写入 ai_brief_json，但右侧备注已有有效的 [AI] 结论，直接还原展示（同样 0 AI 流量）
                existing_acq = str(b.get(acq_col) or "").strip() if acq_col else ""
                if "[AI]" in existing_acq and "暂无" not in existing_acq and "timed out" not in existing_acq.lower():
                    ai_part = existing_acq[existing_acq.index("[AI]"):].strip()
                    links_fallback = [
                        {"title": "OpenAlex OA Books", "url": f"https://openalex.org/works?page=1&filter=default.search:{urllib.parse.quote(str(b.get('title') or ''))},is_oa:true"},
                        {"title": "Open Library", "url": f"https://openlibrary.org/search?q={urllib.parse.quote(str(b.get('title') or ''))}"},
                        {"title": "GDTL Search", "url": f"https://www.globethics.net/gdtl?q={urllib.parse.quote(str(b.get('title') or ''))}"},
                        {"title": "BookFinder", "url": f"https://www.bookfinder.com/search/?title={urllib.parse.quote(str(b.get('title') or ''))}&author={urllib.parse.quote(str(b.get('author') or ''))}&mode=basic&st=sr&ac=qr"},
                        {"title": "Amazon Books", "url": f"https://www.amazon.com/s?k={urllib.parse.quote((str(b.get('title') or '') + ' ' + str(b.get('author') or '')).strip())}&i=stripbooks"},
                    ]
                    recovered = {
                        "ok": True,
                        "cached": True,
                        "id": int(book_id),
                        "title": str(b.get("title") or "").strip(),
                        "model_used": "Saved Briefing · Cached",
                        "analysis": ai_part,
                        "verified_isbn": str(b.get("isbn") or "").strip(),
                        "oa_url": "",
                        "sources": links_fallback,
                    }
                    conn.execute("UPDATE missing_books SET ai_brief_json = ? WHERE id = ?", (jsonlib.dumps(recovered, ensure_ascii=False), book_id))
                    conn.commit()
                    return jsonify(recovered)
        finally:
            conn.close()

        title = str(b.get("title") or "").strip()
        author = str(b.get("author") or "").strip()
        publisher = str(b.get("publisher") or "").strip()
        year = str(b.get("year") or b.get("pub_year") or "").strip()
        isbn = str(b.get("isbn") or "").strip()

        live_meta = _query_free_book_apis(title, author, isbn, timeout=3.5)
        verified_isbn = live_meta["isbn"] or isbn

        links = [
            {"title": "OpenAlex OA Books", "url": f"https://openalex.org/works?page=1&filter=default.search:{urllib.parse.quote(title)},is_oa:true"},
            {"title": "Open Library", "url": f"https://openlibrary.org/search?q={urllib.parse.quote(title)}"},
            {"title": "GDTL Search", "url": f"https://www.globethics.net/gdtl?q={urllib.parse.quote(title)}"},
            {"title": "BookFinder", "url": f"https://www.bookfinder.com/search/?title={urllib.parse.quote(title)}&author={urllib.parse.quote(author)}&mode=basic&st=sr&ac=qr"},
            {"title": "Amazon Books", "url": f"https://www.amazon.com/s?k={urllib.parse.quote((title + ' ' + author).strip())}&i=stripbooks"},
        ]
        if live_meta["oa_url"]:
            links.insert(0, {"title": f"Verified OA: {live_meta['oa_source']}", "url": live_meta["oa_url"]})

        gkey = os.getenv("GEMINI_API_KEY", "").strip()
        if not gkey:
            res_payload = {
                "ok": True,
                "cached": False,
                "id": int(book_id),
                "title": title,
                "model_used": "Open Bibliographic APIs",
                "analysis": (
                    f"1. **Verified Metadata**: {live_meta['edition_note'] or 'No exact Open Library record matched.'}\n"
                    f"2. **ISBN-13**: {verified_isbn or 'Not found in Open Library / Crossref.'}\n"
                    f"3. **Open Access Status**: {live_meta['oa_url'] or 'No verified OA copy found; check GDTL or library e-book vendors.'}"
                ),
                "verified_isbn": verified_isbn,
                "oa_url": live_meta["oa_url"],
                "sources": links,
            }
            conn = get_db()
            try:
                _ensure_mb_ai_cache_col(conn)
                conn.execute("UPDATE missing_books SET ai_brief_json = ? WHERE id = ?", (jsonlib.dumps(res_payload, ensure_ascii=False), book_id))
                conn.commit()
            finally:
                conn.close()
            return jsonify(res_payload)

        prompt = (
            "You are a theological seminary acquisitions librarian (Theological Seminary). "
            "Give a concise, factual 4-bullet acquisitions briefing (max 160 words total, no filler, do not fabricate URLs):\n"
            f"Title: {title}\nAuthor: {author}\nPublisher/Year: {publisher} {year}\n"
            f"Live DB Check -> Verified ISBN: {verified_isbn or 'None'}; "
            f"OA Match: {live_meta['oa_url'] or 'None'}; "
            f"Edition Info: {live_meta['edition_note'] or 'None'}\n\n"
            "1. **Edition & ISBN Check**: Confirm standard edition and ISBN-13.\n"
            "2. **Open Access & E-Book**: State clearly if legally OA or available in EBSCO / ProQuest / Logos / Perlego.\n"
            "3. **Best Acquisition Channel**: Recommend fastest vendor for Malaysia (e.g., Canaan Land, Logos HK, Campus Taiwan, Momentum ID, Amazon, BookFinder).\n"
            "4. **Librarian Action**: Recommend status (Accept to Buy / OA Found / Verify Edition) in one sentence."
        )

        attempts = [
            ("gemini-3.5-flash-lite", "MINIMAL"),
            ("gemini-3.6-flash", "MINIMAL"),
            ("gemini-3.5-flash-lite", None),
        ]

        last_err = ""
        for model_name, think_lvl in attempts:
            gen_cfg = {"temperature": 0.2, "maxOutputTokens": 420}
            if think_lvl:
                gen_cfg["thinkingConfig"] = {"thinkingLevel": think_lvl}
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": gen_cfg,
            }
            ep = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={gkey}"
            req = urllib.request.Request(
                ep,
                data=jsonlib.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    gdata = jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
                cand = (gdata.get("candidates") or [{}])[0]
                parts = ((cand.get("content") or {}).get("parts") or [])
                analysis_text = "\n".join(str(p.get("text") or "") for p in parts if p.get("text")).strip()
                if not analysis_text:
                    continue

                if not verified_isbn:
                    for m in re.finditer(r'(?<![0-9])(97[89][-\s]?(?:[0-9][-\s]?){9}[0-9])(?![0-9])', analysis_text):
                        cand_i = _norm_valid_isbn(m.group(1))
                        if cand_i:
                            verified_isbn = cand_i
                            break

                res_payload = {
                    "ok": True,
                    "cached": False,
                    "id": int(book_id),
                    "title": title,
                    "model_used": f"{model_name} (Fast Verify)",
                    "analysis": analysis_text,
                    "verified_isbn": verified_isbn,
                    "oa_url": live_meta["oa_url"],
                    "sources": links,
                }
                conn = get_db()
                try:
                    _ensure_mb_ai_cache_col(conn)
                    conn.execute("UPDATE missing_books SET ai_brief_json = ? WHERE id = ?", (jsonlib.dumps(res_payload, ensure_ascii=False), book_id))
                    conn.commit()
                finally:
                    conn.close()
                return jsonify(res_payload)
            except Exception as e:
                err_detail = str(e)
                if hasattr(e, "read"):
                    try:
                        err_detail += " " + e.read().decode("utf-8", errors="ignore")[:180]
                    except Exception:
                        pass
                last_err = f"{model_name}: {err_detail}"
                continue

        # 超时/失败时不写入缓存，也不覆盖已有正常备注
        return jsonify({
            "ok": True,
            "cached": False,
            "api_error": True,
            "id": int(book_id),
            "title": title,
            "model_used": "Open Bibliographic APIs (Timeout Fallback)",
            "analysis": (
                f"1. **Live Database Check**: {live_meta['edition_note'] or 'Queried Open Library, OpenAlex & Crossref.'}\n"
                f"2. **Verified ISBN**: {verified_isbn or 'Not found'}\n"
                f"3. **Open Access**: {live_meta['oa_url'] or 'No free OA edition confirmed'}\n"
                f"4. **API Notice**: {last_err[:140]}"
            ),
            "verified_isbn": verified_isbn,
            "oa_url": live_meta["oa_url"],
            "sources": links,
        })

    def _search_isbn_candidates(title: str, author: str = "") -> list:
        import json as jsonlib
        import urllib.request
        import urllib.parse
        import ssl

        ssl_ctx = ssl.create_default_context()
        core_q = re.split(r"[:：—–－=]", str(title or ""))[0].strip() or str(title or "").strip()
        full_title = str(title or "").strip()
        au_clean = re.sub(r"\(eds?\.?\)", "", str(author or ""), flags=re.I).strip()
        au_first = re.split(r"[,，·/]+", au_clean)[0].strip() if au_clean else ""
        au_last = re.split(r"\s+", au_first)[0].strip() if au_first else ""
        q_full = f"{core_q} {au_last}".strip()

        editions = []
        seen_isbns = set()

        def _fetch_json(url: str, method: str = "GET", payload_bytes: bytes = None, extra_headers: dict = None, timeout: float = 4.5):
            hdrs = {"User-Agent": "STMSyllabusPortal/1.0 (library@stm.edu.my)", "Accept": "application/json"}
            if extra_headers:
                hdrs.update(extra_headers)
            req = urllib.request.Request(url, data=payload_bytes, headers=hdrs, method=method)
            with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
                return jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))

        def _push_edition(t, aus, pub, yr, best_isbn, src):
            norm = re.sub(r"[^0-9Xx]", "", str(best_isbn or "")).upper()
            if not norm or norm in seen_isbns or not _is_valid_isbn_code(norm):
                return
            seen_isbns.add(norm)
            editions.append({
                "title": t or core_q,
                "author": aus,
                "publisher": pub,
                "year": yr,
                "isbn": norm,
                "source": src,
                "amazon_url": f"https://www.amazon.com/s?k={urllib.parse.quote(norm)}&i=stripbooks",
                "bookfinder_url": f"https://www.bookfinder.com/search/?isbn={urllib.parse.quote(norm)}&mode=basic&st=sr&ac=qr",
            })

        # Tier 1: Open Library Search API (verified HTTP 200)
        for ol_u in [
            f"https://openlibrary.org/search.json?title={urllib.parse.quote(core_q)}&author={urllib.parse.quote(au_last)}&fields=title,author_name,publisher,first_publish_year,isbn&limit=6" if au_last else "",
            f"https://openlibrary.org/search.json?q={urllib.parse.quote(q_full)}&fields=title,author_name,publisher,first_publish_year,isbn&limit=6",
        ]:
            if not ol_u or editions:
                continue
            try:
                odata = _fetch_json(ol_u, timeout=4.5)
                for doc in (odata.get("docs") or []):
                    t = str(doc.get("title") or "").strip()
                    aus = ", ".join((doc.get("author_name") or [])[:2])
                    if not _mb_title_match_ok(core_q, t, au_first, aus):
                        continue
                    pubs = ", ".join((doc.get("publisher") or [])[:2])
                    yr = str(doc.get("first_publish_year") or "")
                    raw_isbns = [re.sub(r"[^0-9Xx]", "", str(x)).upper() for x in (doc.get("isbn") or [])]
                    v13 = [x for x in raw_isbns if len(x) == 13 and _is_valid_isbn_code(x)]
                    v10 = [x for x in raw_isbns if len(x) == 10 and _is_valid_isbn_code(x)]
                    best = v13[0] if v13 else (v10[0] if v10 else "")
                    if best:
                        _push_edition(t, aus, pubs, yr, best, "Open Library")
            except Exception:
                pass

        # Tier 2: Crossref Works API
        if not editions:
            try:
                cr_u = f"https://api.crossref.org/works?query.bibliographic={urllib.parse.quote(q_full)}&rows=5&mailto={_get_site_cfg()['contact_email']}"
                cdata = _fetch_json(cr_u, timeout=4.5)
                for it in ((cdata.get("message") or {}).get("items") or []):
                    t_list = it.get("title") or []
                    t = str(t_list[0]).strip() if t_list else ""
                    if not _mb_title_match_ok(core_q, t, au_first, ""):
                        continue
                    isbns = [re.sub(r"[^0-9Xx]", "", str(x)).upper() for x in (it.get("ISBN") or [])]
                    v13 = [x for x in isbns if len(x) == 13 and _is_valid_isbn_code(x)]
                    v10 = [x for x in isbns if len(x) == 10 and _is_valid_isbn_code(x)]
                    best = v13[0] if v13 else (v10[0] if v10 else "")
                    if best:
                        pub = str(it.get("publisher") or "").strip()
                        _push_edition(t, au_first, pub, "", best, "Crossref")
            except Exception:
                pass

        # Tier 3: Gemini 3.x Bibliographic Lookup
        if not editions:
            api_key = os.getenv("GEMINI_API_KEY", "").strip()
            if api_key:
                prompt = (
                    "Provide the exact published ISBN-13 (or ISBN-10) for this specific book ONLY if you are certain:\n"
                    f"Title: {full_title}\n"
                    f"Author/Publisher: {au_clean}\n"
                    "Reply ONLY with the verified ISBN digits (e.g. 9789861987453) and publisher name. If unsure, reply UNKNOWN."
                )
                body = jsonlib.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
                for model_name in ("gemini-3.6-flash", "gemini-3.5-flash-lite"):
                    try:
                        ep = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
                        g_resp = _fetch_json(ep, method="POST", payload_bytes=body, extra_headers={"Content-Type": "application/json"}, timeout=12)
                        cand = (g_resp.get("candidates") or [{}])[0]
                        parts = ((cand.get("content") or {}).get("parts") or [])
                        txt = "\n".join(str(p.get("text") or "") for p in parts)
                        found_13 = _extract_valid_isbns(txt)
                        if found_13:
                            _push_edition(full_title, au_first, "", "", found_13[0], f"Gemini ({model_name})")
                            break
                        for m10 in re.finditer(r'(?<![0-9])([0-9][-\s]?){9}[0-9Xx](?![0-9])', txt):
                            c10 = re.sub(r"[^0-9Xx]", "", m10.group(0)).upper()
                            if len(c10) == 10 and _is_valid_isbn_code(c10):
                                _push_edition(full_title, au_first, "", "", c10, f"Gemini ({model_name})")
                                break
                        if editions:
                            break
                    except Exception:
                        pass

        return editions

    @app.route("/api/missing-books/find-isbn", methods=["POST"])
    @require_any_login
    def api_missing_books_find_isbn():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        data = request.get_json(silent=True) or {}
        book_id = data.get("id")
        title = str(data.get("title") or "").strip()
        author = str(data.get("author") or "").strip()
        auto_save = bool(data.get("auto_save", True))

        if book_id and not title:
            conn = get_db()
            try:
                row = conn.execute("SELECT title, author FROM missing_books WHERE id = ?", (book_id,)).fetchone()
                if row:
                    title = str(row["title"] or "").strip()
                    author = author or str(row["author"] or "").strip()
            finally:
                conn.close()

        if not title:
            return jsonify({"ok": False, "error": "Missing title"}), 400

        editions = _search_isbn_candidates(title, author)
        best_isbn = editions[0]["isbn"] if editions else ""

        if best_isbn and book_id and auto_save:
            conn = get_db()
            try:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(missing_books)").fetchall()}
                set_clause = "isbn = ?, updated_at = CURRENT_TIMESTAMP" if "updated_at" in cols else "isbn = ?"
                conn.execute(
                    f"UPDATE missing_books SET {set_clause} WHERE id = ? AND COALESCE(TRIM(isbn), '') = ''",
                    (best_isbn, book_id),
                )
                conn.commit()
            finally:
                conn.close()

        return jsonify({
            "ok": True,
            "id": book_id,
            "title": title,
            "best_isbn": best_isbn,
            "editions": editions,
        })

    @app.route("/api/missing-books/batch-find-isbn", methods=["POST"])
    @require_any_login
    def api_missing_books_batch_find_isbn():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        data = request.get_json(silent=True) or {}
        req_ids = [int(x) for x in (data.get("ids") or []) if str(x).isdigit()]

        conn = get_db()
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(missing_books)").fetchall()}
            set_clause = "isbn = ?, updated_at = CURRENT_TIMESTAMP" if "updated_at" in cols else "isbn = ?"
            if req_ids:
                placeholders = ",".join("?" for _ in req_ids)
                rows = conn.execute(
                    f"SELECT id, title, author, isbn FROM missing_books WHERE id IN ({placeholders}) ORDER BY id ASC",
                    req_ids,
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id, title, author, isbn FROM missing_books WHERE COALESCE(TRIM(isbn), '') = '' ORDER BY id ASC LIMIT 50"
                ).fetchall()

            checked = 0
            filled = 0
            results = []
            for r in rows:
                if (r["isbn"] or "").strip():
                    continue
                checked += 1
                editions = _search_isbn_candidates(r["title"] or "", r["author"] or "")
                best_isbn = editions[0]["isbn"] if editions else ""
                if best_isbn:
                    conn.execute(
                        f"UPDATE missing_books SET {set_clause} WHERE id = ?",
                        (best_isbn, r["id"]),
                    )
                    filled += 1
                    results.append({"id": r["id"], "isbn": best_isbn})
            conn.commit()
            return jsonify({"ok": True, "checked": checked, "filled": filled, "results": results})
        finally:
            conn.close()

    @app.route("/api/missing-books/adopt", methods=["POST"])
    @require_any_login
    def api_missing_books_adopt():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        data = request.get_json(silent=True) or {}
        book_id = data.get("id")
        if not book_id:
            return jsonify({"ok": False, "error": "Missing book id"}), 400

        store_label = str(data.get("store_label") or "").strip()
        price_quote = str(data.get("price_quote") or "").strip()
        isbn_raw = re.sub(r"[^0-9Xx]", "", str(data.get("isbn") or "")).upper()
        item_url = str(data.get("item_url") or "").strip()
        extra_note = str(data.get("extra_note") or "").strip()
        target_status = str(data.get("target_status") or "accepted").strip()
        if target_status not in ("accepted", "oa_found", "ordered", "pending", "declined", "cataloged"):
            target_status = "accepted"

        conn = get_db()
        try:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(missing_books)").fetchall()}
            note_col = "notes" if "notes" in cols else ("note" if "note" in cols else None)
            sel_cols = ["id", "isbn", "status"] + ([note_col] if note_col else [])
            row = conn.execute(f"SELECT {', '.join(sel_cols)} FROM missing_books WHERE id = ?", (book_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "Book record not found"}), 404

            final_isbn = isbn_raw if isbn_raw else str(row["isbn"] or "").strip()
            existing_note = str(row[note_col] or "").strip() if note_col else ""

            parts = [p for p in [store_label, price_quote, extra_note, item_url] if p]
            tag = f"[{' · '.join(parts)}]" if parts else ""
            if tag and tag not in existing_note:
                new_note = f"{existing_note} {tag}".strip() if existing_note else tag
            else:
                new_note = existing_note

            sets = ["status = ?", "isbn = ?"]
            vals = [target_status, final_isbn]
            if note_col:
                sets.append(f"{note_col} = ?")
                vals.append(new_note)
            if target_status == "oa_found" and item_url and "oa_url" in cols:
                sets.append("oa_url = ?")
                vals.append(item_url)
            if "updated_at" in cols:
                sets.append("updated_at = CURRENT_TIMESTAMP")
            vals.append(book_id)

            conn.execute(f"UPDATE missing_books SET {', '.join(sets)} WHERE id = ?", vals)
            conn.commit()
            return jsonify({
                "ok": True,
                "id": book_id,
                "status": target_status,
                "isbn": final_isbn,
                "notes": new_note,
            })
        finally:
            conn.close()

    def _clean_oa_note_text(txt: str) -> str:
        s = str(txt or "")
        s = re.sub(r"\[(?:Open Library|DOAB|Google Books|OA)[^\]]*\]\s*(?:https?://\S+)?", "", s, flags=re.I)
        s = re.sub(r"https?://(?:www\.)?(?:openlibrary\.org|archive\.org|directory\.doabooks\.org|books\.google\.[^\s/]+)\S*", "", s, flags=re.I)
        s = re.sub(r"\s*\|\s*\|\s*", " | ", s)
        return s.strip(" |;,-")

    @app.route("/api/missing-books/reject-oa", methods=["POST"])
    @require_any_login
    def api_missing_books_reject_oa():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        data = request.get_json(silent=True) or {}
        book_id = data.get("id")
        if not book_id:
            return jsonify({"ok": False, "error": "Missing book id"}), 400
        conn = get_db()
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(missing_books)").fetchall()}
            sel_cols = ["id", "status"] + [c for c in ("oa_url", "note", "notes") if c in cols]
            row = conn.execute(f"SELECT {', '.join(sel_cols)} FROM missing_books WHERE id = ?", (book_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": "Book record not found"}), 404
            sets = ["status = 'pending'"]
            vals = []
            if "oa_url" in cols:
                sets.append("oa_url = ''")
            cleaned_primary = ""
            for nc in ("notes", "note"):
                if nc in cols:
                    c_val = _clean_oa_note_text(row[nc])
                    if not cleaned_primary:
                        cleaned_primary = c_val
                    sets.append(f"{nc} = ?")
                    vals.append(c_val)
            if "updated_at" in cols:
                sets.append("updated_at = CURRENT_TIMESTAMP")
            vals.append(book_id)
            conn.execute(f"UPDATE missing_books SET {', '.join(sets)} WHERE id = ?", vals)
            conn.commit()
            return jsonify({"ok": True, "id": book_id, "status": "pending", "oa_url": "", "notes": cleaned_primary})
        finally:
            conn.close()

    def _audit_existing_oa_records_once():
        import json as jsonlib
        import ssl
        import urllib.request
        ssl_ctx = ssl.create_default_context()
        conn = None
        try:
            conn = get_db()
            cols = {r[1] for r in conn.execute("PRAGMA table_info(missing_books)").fetchall()}
            if not cols:
                return
            sel_cols = ["id", "title", "author", "status"] + [c for c in ("oa_url", "note", "notes") if c in cols]
            rows = conn.execute(
                f"SELECT {', '.join(sel_cols)} FROM missing_books "
                "WHERE LOWER(COALESCE(status, '')) IN ('oa_found', 'pending')"
            ).fetchall()
            for r in rows:
                st = str(r["status"] or "").lower()
                oa_u = str(r["oa_url"] or "") if "oa_url" in cols else ""
                n1 = str(r["notes"] or "") if "notes" in cols else ""
                n2 = str(r["note"] or "") if "note" in cols else ""
                combined = f"{oa_u} {n1} {n2}"

                if st == "pending":
                    if "[Open Library" in combined or "openlibrary.org" in combined:
                        sets = []
                        vals = []
                        if "oa_url" in cols and oa_u:
                            sets.append("oa_url = ''")
                        if "notes" in cols:
                            sets.append("notes = ?")
                            vals.append(_clean_oa_note_text(n1))
                        if "note" in cols:
                            sets.append("note = ?")
                            vals.append(_clean_oa_note_text(n2))
                        if sets:
                            vals.append(r["id"])
                            conn.execute(f"UPDATE missing_books SET {', '.join(sets)} WHERE id = ?", vals)
                    continue

                # st == 'oa_found': verify Open Library match against real title
                m_ol = re.search(r"openlibrary\.org/(works|books)/(OL[0-9]+[WM])", combined, re.I)
                if m_ol:
                    kind = m_ol.group(1).lower()
                    olid = m_ol.group(2).upper()
                    is_ok = False
                    try:
                        req = urllib.request.Request(
                            f"https://openlibrary.org/{kind}/{olid}.json",
                            headers={"User-Agent": "STMSyllabusPortal/1.0", "Accept": "application/json"},
                        )
                        with urllib.request.urlopen(req, timeout=7, context=ssl_ctx) as resp:
                            meta = jsonlib.loads(resp.read().decode("utf-8", errors="ignore"))
                        cand_title = str(meta.get("title") or "").strip()
                        if cand_title and _is_verified_book_match(r["title"], r["author"] or "", cand_title, ""):
                            is_ok = True
                    except Exception:
                        is_ok = False

                    if not is_ok:
                        sets = ["status = 'pending'"]
                        vals = []
                        if "oa_url" in cols:
                            sets.append("oa_url = ''")
                        if "notes" in cols:
                            sets.append("notes = ?")
                            vals.append(_clean_oa_note_text(n1))
                        if "note" in cols:
                            sets.append("note = ?")
                            vals.append(_clean_oa_note_text(n2))
                        vals.append(r["id"])
                        conn.execute(f"UPDATE missing_books SET {', '.join(sets)} WHERE id = ?", vals)
            conn.commit()
        except Exception:
            pass
        finally:
            if conn:
                conn.close()

    _audit_existing_oa_records_once()

    @app.route("/api/missing-books/bulk-status", methods=["POST"])
    @require_any_login
    def api_missing_books_bulk_status():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        data = request.get_json(silent=True) or {}
        ids = sorted({int(x) for x in (data.get("ids") or []) if str(x).isdigit()})
        new_status = str(data.get("status") or "").strip()
        if not ids:
            return jsonify({"ok": False, "error": "No books selected"}), 400
        if not new_status:
            return jsonify({"ok": False, "error": "Target status is required"}), 400

        conn = get_db()
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(missing_books)").fetchall()}
            placeholders = ",".join("?" for _ in ids)
            set_clause = "status = ?, updated_at = CURRENT_TIMESTAMP" if "updated_at" in cols else "status = ?"
            cur = conn.execute(
                f"UPDATE missing_books SET {set_clause} WHERE id IN ({placeholders})",
                [new_status] + ids,
            )
            conn.commit()
            return jsonify({"ok": True, "updated": cur.rowcount, "ids": ids, "status": new_status})
        finally:
            conn.close()


    @app.route("/api/missing-books/bulk-delete", methods=["POST"])
    @require_any_login
    def api_missing_books_bulk_delete():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        data = request.get_json(silent=True) or {}
        ids = sorted({int(x) for x in (data.get("ids") or []) if str(x).isdigit()})
        if not ids:
            return jsonify({"ok": False, "error": "No books selected"}), 400

        conn = get_db()
        try:
            placeholders = ",".join("?" for _ in ids)
            cur = conn.execute(f"DELETE FROM missing_books WHERE id IN ({placeholders})", ids)
            conn.commit()
            return jsonify({"ok": True, "deleted": cur.rowcount, "ids": ids})
        finally:
            conn.close()

    @app.route("/api/missing-books/save-note", methods=["POST"])
    @require_any_login
    def api_missing_books_save_note():
        if not _can_access_missing_pool():
            return jsonify({"ok": False, "error": "Forbidden"}), 403
        data = request.get_json(silent=True) or {}
        book_id = data.get("id")
        if not book_id:
            return jsonify({"ok": False, "error": "Missing book id"}), 400

        replace_ai = str(data.get("replace_ai") or "").strip()
        append_note = str(data.get("append_note") or "").strip()
        isbn_val = re.sub(r"[^0-9Xx]", "", str(data.get("isbn") or "")).upper()

        conn = get_db()
        try:
            cols, note_col = _ensure_mb_ai_cache_col(conn)
            if not note_col:
                return jsonify({"ok": False, "error": "No notes column in missing_books table"}), 500

            row = conn.execute(f"SELECT id, isbn, {note_col} FROM missing_books WHERE id = ?", (book_id,)).fetchone()
            if not row:
                return jsonify({"ok": False, "error": f"Book #{book_id} not found"}), 404

            cur_note = str(row[note_col] or "").strip()
            cur_isbn = str(row["isbn"] or "").strip()

            new_note = cur_note
            if replace_ai:
                # 保留用户在 [AI] 之前或之后手写的采购报价备注，仅替换 [AI] 区块
                cleaned_existing = re.sub(r'\[AI(?: Verified)?\][\s\S]*?(?=\n\n|$)', '', cur_note).strip()
                new_note = f"{cleaned_existing}\n{replace_ai}".strip() if cleaned_existing else replace_ai
            elif append_note:
                if append_note not in cur_note:
                    new_note = f"{cur_note}\n{append_note}".strip() if cur_note else append_note

            new_isbn = isbn_val if isbn_val else cur_isbn
            sets = [f"{note_col} = ?", "isbn = ?"]
            vals = [new_note, new_isbn]
            if "updated_at" in cols:
                sets.append("updated_at = CURRENT_TIMESTAMP")
            vals.append(book_id)

            conn.execute(f"UPDATE missing_books SET {', '.join(sets)} WHERE id = ?", vals)
            conn.commit()

            verify = conn.execute(f"SELECT isbn, {note_col} FROM missing_books WHERE id = ?", (book_id,)).fetchone()
            return jsonify({
                "ok": True,
                "id": int(book_id),
                "notes": str(verify[note_col] or ""),
                "isbn": str(verify["isbn"] or ""),
            })
        finally:
            conn.close()
