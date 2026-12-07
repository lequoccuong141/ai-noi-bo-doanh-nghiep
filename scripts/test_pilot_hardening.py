"""Kiểm thử toàn diện Giai đoạn 1 (Pilot Production Hardening) trên DB & thư mục docs TẠM.

Cam kết KHÔNG đụng chạm vào data/app.db, data/docs/ hay kho vector thật của người dùng.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

import app.db as db_mod
import app.learning as learning_mod
import app.main as main_mod
from app.auth import login_rate_limiter
from app.config import settings


def login(client: TestClient, username: str, password: str, ip: str = "10.0.0.10") -> dict[str, str]:
    r = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-Forwarded-For": ip},
    )
    assert r.status_code == 200, f"Login thất bại ({username}): {r.status_code} {r.text}"
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def main() -> None:
    print("=== KIỂM THỬ GIAI ĐOẠN 1: PILOT SECURITY HARDENING (CÁCH LY HOÀN TOÀN) ===")
    tmp_root = Path(tempfile.mkdtemp(prefix="pilot_hardening_test_"))
    tmp_db_path = tmp_root / "test_app.db"
    tmp_docs_dir = tmp_root / "docs"
    tmp_docs_dir.mkdir(parents=True, exist_ok=True)

    orig_demo = settings.DEMO_MODE
    orig_init_pw = settings.INIT_ADMIN_PASSWORD
    orig_docs_dir = settings.DOCS_DIR
    orig_db_global = db_mod.db
    orig_main_db = main_mod.db
    orig_learn_db = learning_mod.db

    try:
        # Khởi tạo DB mới hoàn toàn ở chế độ DEMO_MODE=False
        settings.DEMO_MODE = False
        settings.INIT_ADMIN_PASSWORD = "InitAdmin@2026"
        settings.DOCS_DIR = tmp_docs_dir
        login_rate_limiter.reset()

        test_db = db_mod.Database(database_url=f"sqlite:///{tmp_db_path.as_posix()}")
        db_mod.db = test_db
        main_mod.db = test_db
        learning_mod.db = test_db

        # Mock embedding nhẹ nhàng & xác định để test nhanh không cần gọi model/chạm kho thật
        def fake_embed(text: str) -> list[float]:
            low = text.lower()
            v = [
                1.0 if any(k in low for k in ("lương", "senior", "l5")) else 0.1,
                1.0 if any(k in low for k in ("phép", "nghỉ")) else 0.1,
                1.0 if any(k in low for k in ("thuế", "hóa đơn")) else 0.1,
                0.2,
            ]
            return v

        with patch.object(learning_mod.ai_engine, "embed_query", side_effect=fake_embed):
            with TestClient(main_mod.app) as client:
                # 1. Security Headers + DEMO_MODE=False
                r_home = client.get("/")
                assert r_home.status_code == 200
                assert r_home.headers.get("x-content-type-options") == "nosniff"
                assert r_home.headers.get("x-frame-options") == "DENY"
                assert r_home.headers.get("referrer-policy") == "no-referrer"

                r_health = client.get("/api/health").json()
                assert r_health["demo_mode"] is False
                print("[PASS 1/7] Security Headers (nosniff, DENY, no-referrer) & DEMO_MODE=False")

                # 2. DB mới chỉ có 1 tài khoản admin với must_change_password=True (không có 5 user demo)
                users = test_db.list_users()
                assert len(users) == 1 and users[0]["username"] == "admin" and users[0]["must_change_password"] is True
                print("[PASS 2/7] Khởi tạo DB ở DEMO_MODE=False chỉ tạo 1 admin duy nhất (bắt buộc đổi mật khẩu)")

                # 3. Login Rate-Limiting (5 lần sai -> lần 6 trả HTTP 429)
                for _ in range(5):
                    r_bad = client.post(
                        "/api/auth/login",
                        json={"username": "admin", "password": "WrongPassword1"},
                        headers={"X-Forwarded-For": "10.0.0.99"},
                    )
                    assert r_bad.status_code == 401
                r_locked = client.post(
                    "/api/auth/login",
                    json={"username": "admin", "password": "InitAdmin@2026"},
                    headers={"X-Forwarded-For": "10.0.0.99"},
                )
                assert r_locked.status_code == 429 and "retry-after" in r_locked.headers
                print(f"[PASS 3/7] Chống dò mật khẩu: sau 5 lần sai khóa IP/user trả HTTP 429 (Retry-After={r_locked.headers['retry-after']}s)")

                # 4. Đổi mật khẩu & kiểm tra độ mạnh
                admin_h = login(client, "admin", "InitAdmin@2026", ip="10.0.0.10")
                assert client.get("/api/auth/me", headers=admin_h).json()["must_change_password"] is True
                assert (
                    client.post(
                        "/api/auth/change-password",
                        headers=admin_h,
                        json={"old_password": "InitAdmin@2026", "new_password": "weak"},
                    ).status_code
                    == 422
                )
                assert (
                    client.post(
                        "/api/auth/change-password",
                        headers=admin_h,
                        json={"old_password": "InitAdmin@2026", "new_password": "alllowercase123"},
                    ).status_code
                    == 400
                )
                r_cp = client.post(
                    "/api/auth/change-password",
                    headers=admin_h,
                    json={"old_password": "InitAdmin@2026", "new_password": "StrongAdmin@2026"},
                )
                assert r_cp.status_code == 200 and r_cp.json()["changed"] is True
                assert client.get("/api/auth/me", headers=admin_h).json()["must_change_password"] is False
                # Mật khẩu cũ không đăng nhập được nữa
                assert (
                    client.post(
                        "/api/auth/login",
                        json={"username": "admin", "password": "InitAdmin@2026"},
                        headers={"X-Forwarded-For": "10.0.0.11"},
                    ).status_code
                    == 401
                )
                print("[PASS 4/7] Đổi mật khẩu: chặn mật khẩu yếu, xóa cờ bắt buộc đổi MK, vô hiệu mật khẩu cũ")

                # 5. Quản lý tài khoản: Tạo nhân viên HR + Nhân viên thường -> Khóa tài khoản thu hồi JWT tức thì
                r_emp = client.post(
                    "/api/admin/users",
                    headers=admin_h,
                    json={
                        "username": "nv_test",
                        "full_name": "Nhân Viên Test",
                        "department": "business",
                        "roles": ["employee"],
                        "password": "UserPass@2026",
                    },
                )
                assert r_emp.status_code == 201
                emp_id = r_emp.json()["id"]

                r_hr = client.post(
                    "/api/admin/users",
                    headers=admin_h,
                    json={
                        "username": "hr_test",
                        "full_name": "Nhân Sự Test",
                        "department": "hr",
                        "roles": ["employee", "hr"],
                        "password": "HrPass@2026",
                    },
                )
                assert r_hr.status_code == 201
                hr_id = r_hr.json()["id"]

                emp_h = login(client, "nv_test", "UserPass@2026", ip="10.0.0.20")
                hr_h = login(client, "hr_test", "HrPass@2026", ip="10.0.0.21")

                # Admin không được tự khóa chính mình
                me_admin_id = client.get("/api/auth/me", headers=admin_h).json()["id"]
                assert (
                    client.patch(
                        f"/api/admin/users/{me_admin_id}/status",
                        headers=admin_h,
                        json={"is_active": False},
                    ).status_code
                    == 400
                )

                # Khóa tài khoản nv_test -> token đang dùng lập tức bị từ chối 401
                assert (
                    client.patch(
                        f"/api/admin/users/{emp_id}/status",
                        headers=admin_h,
                        json={"is_active": False},
                    ).status_code
                    == 200
                )
                assert client.get("/api/auth/me", headers=emp_h).status_code == 401
                # Mở khóa lại để test tiếp bước RBAC
                assert (
                    client.patch(
                        f"/api/admin/users/{emp_id}/status",
                        headers=admin_h,
                        json={"is_active": True},
                    ).status_code
                    == 200
                )
                assert client.get("/api/auth/me", headers=emp_h).status_code == 200
                print("[PASS 5/7] Khóa tài khoản nhân viên thu hồi JWT ngay lập tức (401) & chống Admin tự khóa")

                # 6. Quy trình Semantic Cache chờ Admin duyệt + bảo vệ RBAC
                conv = test_db.create_conversation(hr_id, "Hỏi khung lương")
                test_db.add_message(conv["id"], hr_id, "user", "Khung lương bậc Senior L5-L6 là bao nhiêu?")
                hr_msg_id = test_db.add_message(
                    conv["id"],
                    hr_id,
                    "assistant",
                    "Khung lương bậc Senior L5-L6 là từ 40.000.000 đến 65.000.000 VNĐ/tháng.",
                    sources=[{"doc_name": "quy_che_hr.md", "department": "hr", "chunk_index": 0, "score": 0.92, "excerpt": "..."}],
                    found=True,
                )

                # HR bấm 👍 -> chỉ vào trạng thái pending, CHƯA phục vụ đồng nghiệp
                r_fb = client.post(f"/api/messages/{hr_msg_id}/feedback", headers=hr_h, json={"feedback": 1})
                assert r_fb.status_code == 200
                qa_id = r_fb.json()["learned_qa_id"]
                assert qa_id is not None and r_fb.json()["approval_status"] == "pending"

                # Trước khi Admin duyệt: lookup PHẢI trả None!
                assert learning_mod.learning_service.lookup("Khung lương bậc Senior L5-L6 là bao nhiêu?", ["employee", "hr"]) is None

                # Non-admin không được phép duyệt (403)
                assert client.post(f"/api/admin/learning/{qa_id}/approve", headers=hr_h).status_code == 403

                # Admin thấy trong pending_approvals và bấm duyệt
                dash = client.get("/api/admin/learning", headers=admin_h).json()
                assert dash["stats"]["pending_approvals"] == 1
                assert client.post(f"/api/admin/learning/{qa_id}/approve", headers=admin_h).status_code == 200

                # Sau khi Admin duyệt: HR HIT cache tức thì, nhưng nhân viên thường VẪN BỊ CHẶN RBAC!
                hit_hr = learning_mod.learning_service.lookup("Mức khung lương bậc Senior L5-L6?", ["employee", "hr"])
                hit_emp = learning_mod.learning_service.lookup("Mức khung lương bậc Senior L5-L6?", ["employee"])
                assert hit_hr is not None and hit_hr.qa_id == qa_id
                assert hit_emp is None, "LỖI RBAC: Nhân viên thường không được thấy cache HR!"
                print("[PASS 6/7] Quy trình duyệt Semantic Cache: 👍 -> pending (chưa phục vụ) -> Admin duyệt -> HR hit & nhân viên thường bị chặn RBAC")

                # 7. Admin Upload / Xóa tài liệu trên DOCS_DIR tạm (auto_reindex=False, không chạm kho thật)
                assert (
                    client.post(
                        "/api/admin/docs/upload",
                        headers=emp_h,
                        data={"department": "public", "auto_reindex": "false"},
                        files={"file": ("test.md", b"# Hello", "text/markdown")},
                    ).status_code
                    == 403
                )
                # Chặn đuôi file nguy hiểm (.exe)
                assert (
                    client.post(
                        "/api/admin/docs/upload",
                        headers=admin_h,
                        data={"department": "public", "auto_reindex": "false"},
                        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
                    ).status_code
                    == 400
                )
                # Upload hợp lệ vào finance/ (auto_reindex=false)
                r_up = client.post(
                    "/api/admin/docs/upload",
                    headers=admin_h,
                    data={"department": "finance", "auto_reindex": "false"},
                    files={"file": ("chinh_sach_thue_test.md", "# Luật thuế 2026\nNội dung thử nghiệm.".encode("utf-8"), "text/markdown")},
                )
                assert r_up.status_code == 201
                up_data = r_up.json()
                assert up_data["path"] == "finance/chinh_sach_thue_test.md" and up_data["reindexed"] is False
                assert (tmp_docs_dir / "finance" / "chinh_sach_thue_test.md").exists()

                # Chặn Path Traversal khi xóa
                assert client.delete("/api/admin/docs?doc_path=../../app/main.py", headers=admin_h).status_code == 400

                # Xóa hợp lệ
                r_del = client.delete(
                    "/api/admin/docs?doc_path=finance/chinh_sach_thue_test.md&auto_reindex=false",
                    headers=admin_h,
                )
                assert r_del.status_code == 200 and r_del.json()["deleted"] is True
                assert not (tmp_docs_dir / "finance" / "chinh_sach_thue_test.md").exists()
                print("[PASS 7/7] Admin Upload/Xóa tài liệu: phân quyền 403, chặn .exe & path traversal, upload/xóa sạch sẽ")

        print("\nTẤT CẢ 7/7 KIỂM THỬ GIAI ĐOẠN 1 (PILOT HARDENING) ĐỀU ĐẠT!")
    finally:
        settings.DEMO_MODE = orig_demo
        settings.INIT_ADMIN_PASSWORD = orig_init_pw
        settings.DOCS_DIR = orig_docs_dir
        db_mod.db = orig_db_global
        main_mod.db = orig_main_db
        learning_mod.db = orig_learn_db
        login_rate_limiter.reset()
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    main()
