"""Script kiểm thử Bước 2: nạp và chạy trực tiếp model Embedding + LLM bằng PyTorch + Transformers."""

import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.ai_engine import ai_engine
from app.config import settings


def main() -> None:
    print("=== KIỂM THỬ AI ENGINE NHÚNG TRỰC TIẾP (PYTORCH + TRANSFORMERS) ===")
    print(f"Thư mục model : {settings.MODELS_DIR}")
    print(f"Chế độ offline: {settings.OFFLINE_MODE}")
    print(f"LLM           : {settings.LLM_MODEL_ID} (device_pref={settings.LLM_DEVICE})")
    print(f"Embedding     : {settings.EMBED_MODEL_ID} (device_pref={settings.EMBED_DEVICE})")

    print("\n[1/2] Nạp model Embedding (intfloat/multilingual-e5-small)...")
    t0 = time.perf_counter()
    vec = ai_engine.embed_query("Quy trình xin nghỉ phép của công ty như thế nào?")
    t_embed = time.perf_counter() - t0
    print(f"  -> Thành công! Số chiều vector: {len(vec)} | Thời gian (gồm tải/nạp): {t_embed:.2f}s")

    t1 = time.perf_counter()
    _ = ai_engine.embed_query("Chính sách làm việc từ xa")
    print(f"  -> Thời gian embed truy vấn ấm (warm): {(time.perf_counter() - t1) * 1000:.1f} ms")

    print(f"\n[2/2] Nạp model LLM ({settings.LLM_MODEL_ID}) và thử hỏi đáp tiếng Việt...")
    t_load = time.perf_counter()
    _, _, actual_device = ai_engine.load_llm()
    print(f"  -> Đã nạp LLM lên thiết bị [{actual_device}] trong {time.perf_counter() - t_load:.2f}s")

    result = ai_engine.chat(
        messages=[
            {
                "role": "system",
                "content": (
                    "Bạn là trợ lý AI nội bộ doanh nghiệp Việt Nam. BẮT BUỘC chỉ trả lời hoàn toàn bằng tiếng Việt, "
                    "tuyệt đối không dùng tiếng Trung hay ngôn ngữ khác. Chỉ dùng thông tin được cung cấp; "
                    "nếu không có tài liệu thì nói rõ chưa có dữ liệu nội bộ."
                ),
            },
            {
                "role": "user",
                "content": "Xin chào, bạn có thể hỗ trợ nhân viên những việc gì? (Trả lời ngắn gọn trong 3 gạch đầu dòng).",
            },
        ],
        max_new_tokens=180,
    )

    print(
        f"  -> Thành công! Thiết bị: {result.device} | Thời gian: {result.elapsed_seconds:.2f}s | "
        f"Tốc độ: {result.tokens_per_second:.1f} tokens/s "
        f"(prompt={result.prompt_tokens}, output={result.completion_tokens})"
    )
    print("\n--- Câu trả lời từ LLM nội bộ ---")
    print(result.content)
    print("---------------------------------")


if __name__ == "__main__":
    main()
