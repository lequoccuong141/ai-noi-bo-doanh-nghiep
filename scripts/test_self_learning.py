"""Kiểm thử toàn diện 3 nâng cấp Tự học & Tăng tốc:
1. Hybrid Search (Vector Cosine + BM25 RRF) cho truy vấn mã số/từ khóa ngắn.
2. Semantic Cache tự học từ nút 👍 có lọc phân quyền RBAC (không rò rỉ giữa HR và nhân viên) + đo tăng tốc.
3. Vòng lặp Active Learning (👎 -> Admin duyệt & dạy lại -> áp dụng tức thì) + tự xóa cache cũ khi reindex.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

from app.main import app
from app.rag import rag_service


def login(client: TestClient, username: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def main() -> None:
    print("=== KIỂM THỬ TỰ HỌC (SEMANTIC CACHE + HYBRID BM25 + ACTIVE LEARNING) ===")

    # 1. Kiểm thử Hybrid Search (Vector + BM25) với truy vấn mã kỹ thuật ngắn
    it_hits = rag_service.retrieve("Cổng 51820 dùng giao thức gì?", user_roles=["employee", "it"])
    emp_hits = rag_service.retrieve("Cổng 51820 dùng giao thức gì?", user_roles=["employee"])
    assert it_hits and it_hits[0].department == "it", it_hits
    assert len(emp_hits) == 0, f"RBAC bị hở: {emp_hits}"
    print(f"[PASS 1/5] Hybrid Vector+BM25: IT tìm đúng [{it_hits[0].doc_name}] score={it_hits[0].score:.4f} | Nhân viên bị chặn 100%")

    with TestClient(app) as client:
        emp_h = login(client, "nhanvien", "NhanVien@123")
        hr_h = login(client, "hr", "Hr@123456")
        admin_h = login(client, "admin", "Admin@123")

        # 2. HR hỏi khung lương -> bấm 👍 -> AI tự học vào Semantic Cache với quyền HR
        r_hr_first = client.post(
            "/api/chat",
            headers=hr_h,
            json={"question": "Khung lương bậc Senior L5-L6 của công ty là bao nhiêu?"},
        )
        assert r_hr_first.status_code == 200
        d1 = r_hr_first.json()
        assert d1["found"] is True
        hr_msg_id = d1["message_id"]
        t_llm = d1["elapsed_seconds"]

        r_fb = client.post(
            f"/api/messages/{hr_msg_id}/feedback",
            headers=hr_h,
            json={"feedback": 1},
        )
        assert r_fb.status_code == 200 and r_fb.json()["learned_qa_id"] is not None
        assert r_fb.json()["approval_status"] == "pending"
        qa_id = r_fb.json()["learned_qa_id"]
        # Admin duyệt đề xuất 👍 mới chính thức đưa vào Semantic Cache dùng chung
        assert client.post(f"/api/admin/learning/{qa_id}/approve", headers=admin_h).status_code == 200
        print(f"[PASS 2/5] HR bấm 👍 -> vào hàng chờ -> Admin đã duyệt qa_id={qa_id} (lần đầu LLM mất {t_llm}s)")

        # 3. BẢO MẬT RBAC TRÊN CACHE: Nhân viên thường hỏi ĐÚNG câu lương HR -> PHẢI BỊ CHẶN!
        r_emp_try = client.post(
            "/api/chat",
            headers=emp_h,
            json={"question": "Khung lương bậc Senior L5-L6 của công ty là bao nhiêu?"},
        )
        assert r_emp_try.status_code == 200
        d_emp = r_emp_try.json()
        assert d_emp["found"] is False and d_emp["response_type"] == "not_found", d_emp
        print("[PASS 3/5] Bảo mật Semantic Cache: Nhân viên hỏi lại câu HR đã cache -> BỊ CHẶN hoàn toàn (không rò rỉ!)")

        # 4. TĂNG TỐC: HR hỏi lại câu diễn đạt gần giống -> HIT Semantic Cache tức thì!
        t0 = time.perf_counter()
        r_hr_cached = client.post(
            "/api/chat",
            headers=hr_h,
            json={"question": "Mức khung lương bậc Senior L5-L6 của công ty là bao nhiêu?"},
        )
        wall_ms = (time.perf_counter() - t0) * 1000
        assert r_hr_cached.status_code == 200
        d_cached = r_hr_cached.json()
        assert d_cached["response_type"] == "cached", d_cached
        print(f"[PASS 4/5] Semantic Cache HIT cho HR -> response_type='cached' trong {wall_ms:.1f} ms (so với {t_llm}s khi gọi LLM!)")

        # 5. Active Learning: Nhân viên báo 👎 -> Admin duyệt & dạy câu mới -> Nhân viên hỏi được trả lời ngay + kiểm tra reindex xóa cache 👍
        r_emp_chat = client.post(
            "/api/chat",
            headers=emp_h,
            json={"question": "Quy định đồng phục thứ Sáu của công ty như thế nào?"},
        )
        neg_msg_id = r_emp_chat.json()["message_id"]
        assert client.post(
            f"/api/messages/{neg_msg_id}/feedback",
            headers=emp_h,
            json={"feedback": -1, "note": "Công ty mới bổ sung quy định mặc áo polo thứ Sáu"},
        ).status_code == 200

        # Non-admin phải bị chặn 403
        assert client.get("/api/admin/learning", headers=emp_h).status_code == 403

        dash = client.get("/api/admin/learning", headers=admin_h).json()
        assert any(i["message_id"] == neg_msg_id for i in dash["negative_feedback"])

        teach_res = client.post(
            "/api/admin/learning/teach",
            headers=admin_h,
            json={
                "question": "Quy định đồng phục thứ Sáu của công ty như thế nào?",
                "corrected_answer": "Vào thứ Sáu hàng tuần, nhân viên mặc áo polo đồng phục công ty (hoặc trang phục smart-casual lịch sự).",
                "department": "public",
                "resolve_message_id": neg_msg_id,
            },
        )
        assert teach_res.status_code == 201
        taught_qa_id = teach_res.json()["qa_id"]

        # Nhân viên hỏi lại -> nhận ngay câu chuẩn Admin vừa dạy!
        r_after = client.post(
            "/api/chat",
            headers=emp_h,
            json={"question": "Thứ Sáu công ty quy định mặc đồng phục gì?"},
        ).json()
        assert r_after["response_type"] == "cached" and "polo" in r_after["answer"].lower(), r_after

        # Admin reindex -> tự động xóa cache tự học từ 👍 (giữ sạch dữ liệu cũ)
        re_res = client.post("/api/admin/reindex", headers=admin_h).json()
        assert re_res["cache_invalidated"] >= 1, re_res

        # Dọn mục test Admin vừa dạy để giữ sạch DB
        assert client.delete(f"/api/admin/learning/{taught_qa_id}", headers=admin_h).status_code == 200
        print(
            f"[PASS 5/5] Active Learning (👎 -> Admin dạy -> áp dụng tức thì) & tự xóa {re_res['cache_invalidated']} cache cũ khi reindex!"
        )

    print("\nTẤT CẢ 5/5 KIỂM THỬ TỰ HỌC + TĂNG TỐC + BẢO MẬT RBAC ĐỀU ĐẠT!")


if __name__ == "__main__":
    main()
