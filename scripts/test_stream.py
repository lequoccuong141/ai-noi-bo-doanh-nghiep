"""Kiểm thử SSE token-by-token streaming (/api/chat/stream) giống ChatGPT."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from fastapi.testclient import TestClient

from app.main import app


def main() -> None:
    print("=== KIỂM THỬ STREAMING TỪNG TOKEN (/api/chat/stream) ===")
    with TestClient(app) as client:
        tok = client.post(
            "/api/auth/login", json={"username": "nhanvien", "password": "NhanVien@123"}
        ).json()["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        # 1. Greeting stream
        events = []
        with client.stream("POST", "/api/chat/stream", headers=headers, json={"question": "Bạn là ai?"}) as r:
            assert r.status_code == 200
            for line in r.iter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[6:]))
        types = [e["type"] for e in events]
        assert "meta" in types and "delta" in types and "saved" in types, types
        print("[PASS 1/2] Greeting SSE stream ->", types)

        # 2. Real RAG token-by-token streaming from Qwen2.5
        events2 = []
        with client.stream(
            "POST",
            "/api/chat/stream",
            headers=headers,
            json={"question": "Tôi muốn xin nghỉ phép 4 ngày thì cần gửi đơn trước mấy ngày và ai duyệt?"},
        ) as r:
            assert r.status_code == 200
            for line in r.iter_lines():
                if line.startswith("data: "):
                    events2.append(json.loads(line[6:]))

        statuses = [e["message"] for e in events2 if e["type"] == "status"]
        deltas = [e["content"] for e in events2 if e["type"] == "delta"]
        saved = [e for e in events2 if e["type"] == "saved"][-1]
        assert len(deltas) >= 5, f"Expected multi-chunk token stream, got {len(deltas)}"
        assert saved["found"] is True and len(saved["sources"]) >= 1
        print(f"[PASS 2/2] RAG SSE stream -> {len(deltas)} mảnh token | trạng thái={statuses}")
        print(
            f"  Đã lưu DB msg_id={saved['message_id']} | thời gian={saved['elapsed_seconds']}s | "
            f"tốc độ={saved['tokens_per_second']} tok/s"
        )
        print("  Nội dung stream:", "".join(deltas)[:220].replace("\n", " "))

    print("\nSTREAMING SSE HOẠT ĐỘNG MƯỢT MÀ!")


if __name__ == "__main__":
    main()
