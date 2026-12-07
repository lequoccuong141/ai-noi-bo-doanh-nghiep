"""Script sao lưu an toàn cơ sở dữ liệu SQLite (online backup) và cấu hình tài liệu nội bộ."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import settings
from app.db import _resolve_sqlite_path


def main() -> None:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = (ROOT_DIR / "backups" / f"backup_{ts}").resolve()
    backup_dir.mkdir(parents=True, exist_ok=True)

    # 1. Online backup SQLite (an toàn ngay cả khi server FastAPI đang chạy)
    app_db = _resolve_sqlite_path(settings.DATABASE_URL)
    if app_db.exists():
        dst_db = backup_dir / "app.db"
        with sqlite3.connect(str(app_db)) as src, sqlite3.connect(str(dst_db)) as dst:
            src.backup(dst)
        print(f"Đã sao lưu cơ sở dữ liệu ứng dụng -> {dst_db}")

    # 2. Sao lưu kho vector cục bộ (nếu đang chạy chế độ SQLite local)
    local_vec_db = settings.QDRANT_PATH / f"{settings.QDRANT_COLLECTION}.sqlite3"
    if local_vec_db.exists():
        dst_vec = backup_dir / local_vec_db.name
        with sqlite3.connect(str(local_vec_db)) as src, sqlite3.connect(str(dst_vec)) as dst:
            src.backup(dst)
        print(f"Đã sao lưu kho vector cục bộ      -> {dst_vec}")

    # 3. Sao lưu tài liệu nguồn nội bộ
    if settings.DOCS_DIR.exists():
        shutil.copytree(settings.DOCS_DIR, backup_dir / "docs", dirs_exist_ok=True)
        print(f"Đã sao lưu tài liệu gốc           -> {backup_dir / 'docs'}")

    print(f"\nHoàn tất sao lưu tại: {backup_dir}")


if __name__ == "__main__":
    main()
