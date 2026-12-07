"""Script nạp (index) toàn bộ tài liệu nội bộ trong data/docs/ vào kho vector Qdrant."""

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.rag import rag_service


def main() -> None:
    print("=== NẠP TÀI LIỆU NỘI BỘ VÀO QDRANT ===")
    stats = rag_service.ingest_directory(recreate=True)
    print(f"Thư mục tài liệu: {stats['docs_dir']}")
    print(f"Collection      : {stats['collection']}")
    print(f"Tổng số tệp     : {stats['files_indexed']}")
    print(f"Tổng số đoạn    : {stats['total_chunks']}")
    print("\nChi tiết phân quyền:")
    for item in stats["details"]:
        print(
            f"  - {item['doc_path']} | phòng={item['department']} | "
            f"quyền={item['allowed_roles']} | {item['chunks']} đoạn"
        )
    rag_service.close()


if __name__ == "__main__":
    main()
