"""Script kiểm thử Bước 3: RAG có phân quyền RBAC ngay ở bước truy xuất Qdrant."""

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.rag import rag_service


def run_case(title: str, question: str, roles: list[str]) -> None:
    print(f"\n==================== {title} ====================")
    print(f"Vai trò : {roles}")
    print(f"Câu hỏi : {question}")

    # In điểm số thô (min_score=0.0) để kiểm chứng phân quyền ở tầng truy xuất Qdrant
    raw_chunks = rag_service.retrieve(question=question, user_roles=roles, top_k=3, min_score=0.0)
    print("Top truy xuất (đã lọc quyền tại Qdrant):")
    for ch in raw_chunks:
        print(f"  * [{ch.doc_name}] (dept={ch.department}, chunk={ch.chunk_index}) score={ch.score:.4f}")

    res = rag_service.answer_question(question=question, user_roles=roles)
    print(f"\nKết quả (found={res.found} | device={res.device} | {res.elapsed_seconds:.2f}s | {res.tokens_per_second:.1f} tok/s):")
    print(res.answer)
    if res.sources:
        print("Nguồn trích dẫn trả về API:", [f"{s.doc_name}#chunk{s.chunk_index} ({s.score:.3f})" for s in res.sources])


def main() -> None:
    # Đảm bảo dữ liệu đã được index mới nhất
    rag_service.ingest_directory(recreate=True)

    # Case 1: Nhân viên thường hỏi quy định nghỉ phép (tài liệu public -> ĐƯỢC PHÉP)
    run_case(
        "CASE 1: Nhân viên hỏi nghỉ phép (public - ĐƯỢC PHÉP)",
        "Tôi muốn xin nghỉ phép 4 ngày thì phải gửi đơn trước mấy ngày và ai phê duyệt?",
        roles=["employee"],
    )

    # Case 2: Nhân viên thường hỏi khung lương Senior (tài liệu HR -> BỊ CHẶN Ở QDRANT)
    run_case(
        "CASE 2: Nhân viên thường hỏi khung lương HR (hr - PHẢI BỊ CHẶN)",
        "Khung lương bậc Senior L5-L6 của công ty là bao nhiêu?",
        roles=["employee"],
    )

    # Case 3: Nhân sự (HR) hỏi đúng câu khung lương đó (tài liệu HR -> ĐƯỢC PHÉP)
    run_case(
        "CASE 3: Nhân viên HR hỏi khung lương Senior (hr - ĐƯỢC PHÉP)",
        "Khung lương bậc Senior L5-L6 của công ty là bao nhiêu?",
        roles=["hr"],
    )

    # Case 4: Câu hỏi hoàn toàn ngoài phạm vi tài liệu nội bộ -> BÁO KHÔNG TÌM THẤY
    run_case(
        "CASE 4: Câu hỏi ngoài phạm vi tài liệu công ty",
        "Giá cổ phiếu Tesla hôm nay là bao nhiêu USD?",
        roles=["admin"],
    )

    rag_service.close()


if __name__ == "__main__":
    main()
