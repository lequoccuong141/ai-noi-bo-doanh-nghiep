"""Kiểm thử tự động Bước 4 & 5: FastAPI + JWT Auth + RBAC + Lịch sử chat + Phản hồi + Cách ly người dùng."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

from app.main import app


def login(client: TestClient, username: str, password: str) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, f"Login failed for {username}: {resp.text}"
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def main() -> None:
    print("=== KIỂM THỬ API FASTAPI + XÁC THỰC + PHÂN QUYỀN + LỊCH SỬ ===")
    with TestClient(app) as client:
        # 1. Health & Web UI
        r = client.get("/api/health")
        assert r.status_code == 200
        h = r.json()
        print(f"[PASS 1/8] /api/health -> offline={h['offline_mode']}, chunks={h['indexed_chunks']}, backend={h['vector_backend']}")
        assert client.get("/").status_code == 200

        # 2. Chặn truy cập chưa đăng nhập
        r = client.post("/api/chat", json={"question": "Quy định nghỉ phép?"})
        assert r.status_code == 401
        print("[PASS 2/8] Chặn /api/chat khi chưa đăng nhập (HTTP 401)")

        # 3. Đăng nhập nhân viên thường -> chỉ thấy tài liệu public, bị chặn admin API
        emp_headers = login(client, "nhanvien", "NhanVien@123")
        docs_emp = client.get("/api/docs", headers=emp_headers).json()
        assert set(docs_emp["allowed_departments"]) == {"public"}, docs_emp
        assert all(d["department"] == "public" for d in docs_emp["documents"])
        assert client.post("/api/admin/reindex", headers=emp_headers).status_code == 403
        print(f"[PASS 3/8] Nhân viên chỉ thấy {len(docs_emp['documents'])} tài liệu public và bị chặn /api/admin/reindex (HTTP 403)")

        # 4. Nhân viên hỏi tài liệu mật HR -> bị chặn ở tầng RAG (found=False)
        r_blocked = client.post(
            "/api/chat",
            headers=emp_headers,
            json={"question": "Khung lương bậc Senior L5-L6 của công ty là bao nhiêu?"},
        )
        assert r_blocked.status_code == 200
        d_blocked = r_blocked.json()
        assert d_blocked["found"] is False and len(d_blocked["sources"]) == 0
        print("[PASS 4/8] Nhân viên hỏi khung lương HR -> found=False (không rò rỉ dữ liệu)")

        # 5. Nhân viên hỏi quy định nghỉ phép (public) -> found=True + lưu lịch sử + đánh giá
        r_ok = client.post(
            "/api/chat",
            headers=emp_headers,
            json={"question": "Tôi muốn xin nghỉ phép 4 ngày thì phải gửi đơn trước mấy ngày và ai phê duyệt?"},
        )
        assert r_ok.status_code == 200
        d_ok = r_ok.json()
        assert d_ok["found"] is True and len(d_ok["sources"]) >= 1
        emp_conv_id = d_ok["conversation_id"]
        emp_msg_id = d_ok["message_id"]
        print(f"[PASS 5/8] Nhân viên hỏi nghỉ phép -> found=True ({d_ok['elapsed_seconds']}s), nguồn={[s['doc_name'] for s in d_ok['sources']]}")

        r_fb = client.post(
            f"/api/messages/{emp_msg_id}/feedback",
            headers=emp_headers,
            json={"feedback": 1, "note": "Chính xác, rõ ràng"},
        )
        assert r_fb.status_code == 200 and r_fb.json()["saved"] is True
        msgs = client.get(f"/api/conversations/{emp_conv_id}/messages", headers=emp_headers).json()["messages"]
        assert len(msgs) == 2 and msgs[1]["feedback"] == 1
        print("[PASS 6/8] Lịch sử hội thoại + đánh giá phản hồi 👍 đã lưu vào SQLite")

        # 7. Đăng nhập HR -> hỏi đúng câu khung lương -> ĐƯỢC PHÉP + kiểm tra cách ly lịch sử người khác
        hr_headers = login(client, "hr", "Hr@123456")
        assert client.get(f"/api/conversations/{emp_conv_id}/messages", headers=hr_headers).status_code == 404
        r_hr = client.post(
            "/api/chat",
            headers=hr_headers,
            json={"question": "Khung lương bậc Senior L5-L6 của công ty là bao nhiêu?"},
        )
        assert r_hr.status_code == 200
        d_hr = r_hr.json()
        assert d_hr["found"] is True and any(s["department"] == "hr" for s in d_hr["sources"])
        print(f"[PASS 7/8] HR hỏi khung lương -> found=True ({d_hr['elapsed_seconds']}s) & bị chặn đọc lịch sử của nhân viên khác (HTTP 404)")

        # 8. Admin reindex & danh sách tài khoản
        admin_headers = login(client, "admin", "Admin@123")
        r_re = client.post("/api/admin/reindex", headers=admin_headers)
        assert r_re.status_code == 200 and r_re.json()["files_indexed"] >= 5
        r_users = client.get("/api/admin/users", headers=admin_headers)
        assert r_users.status_code == 200 and len(r_users.json()["users"]) >= 5
        print(f"[PASS 8/8] Admin nạp lại {r_re.json()['files_indexed']} tệp & xem {len(r_users.json()['users'])} tài khoản thành công")

    print("\nTẤT CẢ 8/8 KIỂM THỬ BƯỚC 4 & 5 ĐỀU ĐẠT!")


if __name__ == "__main__":
    main()
