"""Kiểm thử khả năng ghi nhớ hội thoại đa lượt (nhớ thông tin cá nhân + hỏi nối tiếp RAG)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

from app.main import app


def main() -> None:
    print("=== KIỂM THỬ BỘ NHỚ HỘI THOẠI ĐA LƯỢT ===")
    with TestClient(app) as client:
        tok = client.post(
            "/api/auth/login", json={"username": "nhanvien", "password": "NhanVien@123"}
        ).json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}

        # Lượt 1: Giới thiệu tên và phòng ban
        r1 = client.post(
            "/api/chat",
            headers=h,
            json={"question": "Chào bạn, mình tên là Cường và đang làm ở phòng Kinh doanh."},
        ).json()
        conv_id = r1["conversation_id"]
        assert r1["response_type"] == "general", r1
        print(f"[Lượt 1] ({r1['elapsed_seconds']}s): {r1['answer'][:140]}")

        # Lượt 2: Kiểm tra AI có nhớ tên + phòng ban vừa nói không
        r2 = client.post(
            "/api/chat",
            headers=h,
            json={
                "conversation_id": conv_id,
                "question": "Bạn còn nhớ tên mình và phòng ban mình vừa nói không?",
            },
        ).json()
        ans2_low = r2["answer"].lower()
        assert "cường" in ans2_low and "kinh doanh" in ans2_low, r2
        print(f"[PASS Lượt 2 - Nhớ tên & phòng ban] ({r2['elapsed_seconds']}s): {r2['answer'][:160]}")

        # Lượt 3: Hỏi tài liệu nội bộ
        r3 = client.post(
            "/api/chat",
            headers=h,
            json={
                "conversation_id": conv_id,
                "question": "Quy định nghỉ phép năm cho nhân viên chính thức được bao nhiêu ngày?",
            },
        ).json()
        assert r3["found"] is True
        print(f"[PASS Lượt 3 - RAG] ({r3['elapsed_seconds']}s): {r3['answer'][:140]}")

        # Lượt 4: Hỏi nối tiếp ngắn KHÔNG nhắc lại từ khóa "nghỉ phép"
        r4 = client.post(
            "/api/chat",
            headers=h,
            json={
                "conversation_id": conv_id,
                "question": "Còn nếu 4 ngày thì phải gửi đơn trước mấy ngày?",
            },
        ).json()
        assert r4["found"] is True and any("nghi_phep" in s["doc_name"] for s in r4["sources"]), r4
        print(f"[PASS Lượt 4 - Hỏi nối tiếp RAG] ({r4['elapsed_seconds']}s): {r4['answer'][:160]}")

    print("\nTẤT CẢ KIỂM THỬ GHI NHỚ HỘI THOẠI ĐỀU ĐẠT!")


if __name__ == "__main__":
    main()
