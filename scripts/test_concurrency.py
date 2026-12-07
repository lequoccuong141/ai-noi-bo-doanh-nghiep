"""Kiểm thử Bước 6: Hàng đợi giới hạn đồng thời (HTTP 429) và truy cập đa người dùng song song."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import httpx

from app.main import app, queue_guard
from app.queue_guard import LLMQueueGuard, QueueFullError
from app.rag import RAGAnswer, RetrievedChunk


async def test_queue_guard_unit() -> None:
    guard = LLMQueueGuard(max_concurrent=1, max_queue_size=2)
    peak_active = 0
    current_active = 0
    ok_count = 0
    rejected_count = 0

    async def worker() -> None:
        nonlocal peak_active, current_active, ok_count, rejected_count
        try:
            async with guard.acquire():
                current_active += 1
                peak_active = max(peak_active, current_active)
                await asyncio.sleep(0.15)
                current_active -= 1
                ok_count += 1
        except QueueFullError:
            rejected_count += 1

    # 1 đang chạy + 2 trong hàng đợi = 3 thành công; 2 yêu cầu thừa bị từ chối sạch
    await asyncio.gather(*(worker() for _ in range(5)))
    assert peak_active == 1, f"peak_active={peak_active}"
    assert ok_count == 3, f"ok_count={ok_count}"
    assert rejected_count == 2, f"rejected_count={rejected_count}"
    print(f"[PASS 1/3] LLMQueueGuard: peak_active={peak_active}, thành công={ok_count}, từ chối quá tải={rejected_count}")


async def test_multi_user_api_and_backpressure() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        # Đăng nhập đồng thời 4 vai trò khác nhau
        creds = [
            ("nhanvien", "NhanVien@123"),
            ("hr", "Hr@123456"),
            ("it", "It@123456"),
            ("finance", "Finance@123"),
        ]
        login_resps = await asyncio.gather(
            *(client.post("/api/auth/login", json={"username": u, "password": p}) for u, p in creds)
        )
        tokens = {}
        for (u, _), r in zip(creds, login_resps):
            assert r.status_code == 200, r.text
            tokens[u] = {"Authorization": f"Bearer {r.json()['access_token']}"}

        # Kiểm thử phân quyền /api/docs đồng thời giữa 4 tài khoản
        doc_resps = await asyncio.gather(
            *(client.get("/api/docs", headers=tokens[u]) for u, _ in creds)
        )
        dept_map = {u: set(r.json()["allowed_departments"]) for (u, _), r in zip(creds, doc_resps)}
        assert dept_map["nhanvien"] == {"public"}
        assert dept_map["hr"] == {"public", "hr"}
        assert dept_map["it"] == {"public", "it"}
        assert dept_map["finance"] == {"public", "finance"}
        print("[PASS 2/3] Đăng nhập và kiểm tra phân quyền /api/docs đồng thời cho 4 phòng ban không rò rỉ")

        # Kiểm thử hàng đợi /api/chat trả HTTP 429 khi quá tải (mô phỏng LLM mất 0.25s để test nhanh & xác định)
        orig_max_queue = queue_guard.max_queue_size
        queue_guard.max_queue_size = 1  # cho phép 1 đang chạy + 1 chờ -> tối đa 2 đồng thời

        def fake_slow_rag(question: str, user_roles: list[str], chat_history=None, mode: str = "auto"):
            import time

            time.sleep(0.25)
            return RAGAnswer(
                answer=f"Trả lời thử nghiệm cho vai trò {user_roles}",
                found=True,
                sources=[
                    RetrievedChunk(
                        doc_name="quy_dinh_nghi_phep.md",
                        doc_path="public/quy_dinh_nghi_phep.md",
                        department="public",
                        allowed_roles=["employee"],
                        chunk_index=0,
                        score=0.91,
                        text="Đoạn kiểm thử tải đồng thời.",
                    )
                ],
                elapsed_seconds=0.25,
                tokens_per_second=10.0,
                device="cpu",
            )

        try:
            with patch("app.main.rag_service.answer_question", side_effect=fake_slow_rag):
                burst = await asyncio.gather(
                    client.post("/api/chat", headers=tokens["nhanvien"], json={"question": "Câu hỏi tải 1"}),
                    client.post("/api/chat", headers=tokens["hr"], json={"question": "Câu hỏi tải 2"}),
                    client.post("/api/chat", headers=tokens["it"], json={"question": "Câu hỏi tải 3"}),
                    client.post("/api/chat", headers=tokens["finance"], json={"question": "Câu hỏi tải 4"}),
                    client.get("/api/health"),  # Health check vẫn phải phản hồi nhanh trong lúc LLM bận!
                )
        finally:
            queue_guard.max_queue_size = orig_max_queue

        chat_statuses = [r.status_code for r in burst[:4]]
        health_status = burst[4].status_code
        assert health_status == 200
        assert chat_statuses.count(200) == 2, f"Expected 2x200, got {chat_statuses}"
        assert chat_statuses.count(429) == 2, f"Expected 2x429, got {chat_statuses}"
        print(f"[PASS 3/3] Bắn 4 yêu cầu /api/chat cùng lúc -> statuses={chat_statuses} (2 thành công, 2 HTTP 429 bảo vệ hệ thống) & /api/health={health_status}")


async def main() -> None:
    print("=== KIỂM THỬ BƯỚC 6: ĐA NGƯỜI DÙNG & HÀNG ĐỢI CHỐNG QUÁ TẢI ===")
    await test_queue_guard_unit()
    await test_multi_user_api_and_backpressure()
    print("\nTẤT CẢ 3/3 KIỂM THỬ ĐA NGƯỜI DÙNG & HÀNG ĐỢI ĐỀU ĐẠT!")


if __name__ == "__main__":
    asyncio.run(main())
