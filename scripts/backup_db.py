#!/usr/bin/env python3
import argparse
import sqlite3
from datetime import datetime
from pathlib import Path


def backup_database(db_path: Path, out_dir: Path, keep: int = 7) -> Path:
    if not db_path.is_file():
        raise FileNotFoundError(f"Database not found: {db_path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    tmp_file = out_dir / f"syllabus_{ts}.db.tmp"
    final_file = out_dir / f"syllabus_{ts}.db"

    src_conn = sqlite3.connect(str(db_path), timeout=30.0)
    dst_conn = sqlite3.connect(str(tmp_file))
    try:
        src_conn.backup(dst_conn)
        dst_conn.commit()
        check = dst_conn.execute("PRAGMA integrity_check").fetchone()
        if not check or str(check[0]).lower() != "ok":
            raise RuntimeError(f"Integrity check failed: {check}")
    except Exception:
        dst_conn.close()
        src_conn.close()
        if tmp_file.exists():
            tmp_file.unlink()
        raise

    dst_conn.close()
    src_conn.close()
    tmp_file.replace(final_file)

    backups = sorted(out_dir.glob("syllabus_*.db"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in backups[keep:]:
        old.unlink(missing_ok=True)
    return final_file


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Online SQLite backup for Course Outline Portal")
    parser.add_argument("--db", type=Path, default=root / "data" / "syllabus.db")
    parser.add_argument("--out", type=Path, default=root / "db_backups")
    parser.add_argument("--keep", type=int, default=7)
    args = parser.parse_args()

    created = backup_database(args.db, args.out, args.keep)
    print(f"[OK] Verified SQLite backup created: {created} ({created.stat().st_size / 1024.0:.1f} KB)")
