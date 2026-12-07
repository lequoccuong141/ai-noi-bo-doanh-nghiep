"""Module RAG nội bộ với phân quyền truy cập (RBAC) áp dụng ngay lúc truy xuất."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading
import uuid
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Iterator

from app.ai_engine import ai_engine
from app.config import settings
from app.learning import learning_service
from app.vector_store import VectorRecord, create_vector_store

# Ánh xạ thư mục tài liệu -> danh sách vai trò được phép truy xuất
DEPARTMENT_ALLOWED_ROLES: dict[str, list[str]] = {
    "public": ["employee", "hr", "it", "finance", "admin"],
    "hr": ["hr", "admin"],
    "it": ["it", "admin"],
    "finance": ["finance", "admin"],
}

SUPPORTED_EXTENSIONS = {".md", ".txt", ".pdf", ".docx"}

NO_ANSWER_MESSAGE = (
    "Không tìm thấy thông tin đủ căn cứ trong các tài liệu nội bộ mà tài khoản của bạn "
    "được phép truy cập. Vui lòng kiểm tra lại câu hỏi hoặc liên hệ bộ phận phụ trách."
)

RAG_SYSTEM_PROMPT = (
    "Bạn là trợ lý AI nội bộ doanh nghiệp Việt Nam. Hãy tuân thủ NGHIÊM NGẶT các quy tắc sau:\n"
    "1. BẮT BUỘC chỉ trả lời hoàn toàn bằng tiếng Việt, tuyệt đối không dùng tiếng Trung hay ngôn ngữ khác.\n"
    "2. Ghi nhớ mạch hội thoại trước đó trong cùng cuộc trò chuyện để hiểu câu hỏi nối tiếp tự nhiên.\n"
    "3. CHỈ sử dụng số liệu, quy trình từ phần 'Tài liệu nội bộ được phép truy cập' bên dưới. "
    "Không suy diễn, không tự bịa số liệu hay quy trình không có trong tài liệu.\n"
    "4. Luôn ghi chính xác tên tệp thực tế nằm trong ngoặc vuông từ phần Nguồn bên dưới "
    "(ví dụ: [quy_dinh_nghi_phep.md]), tuyệt đối KHÔNG viết chữ [Tên_tệp] hay [tên_tệp].\n"
    "5. Nếu các đoạn tài liệu được cung cấp KHÔNG chứa thông tin để trả lời câu hỏi, hãy trả lời đúng câu: "
    f"\"{NO_ANSWER_MESSAGE}\""
)

GENERAL_SYSTEM_PROMPT = (
    "Bạn là Trợ lý AI thông minh nội bộ doanh nghiệp Việt Nam, chạy hoàn toàn nội bộ (offline).\n"
    "QUY TẮC BẮT BUỘC:\n"
    "1. BẮT BUỘC chỉ trả lời hoàn toàn bằng tiếng Việt tự nhiên, rõ ràng, chuyên nghiệp; tuyệt đối không dùng tiếng Trung.\n"
    "2. LUÔN ghi nhớ và sử dụng chính xác các thông tin người dùng đã cung cấp trong lịch sử hội thoại trước đó "
    "(như tên, phòng ban, yêu cầu, câu trả lời trước đó) để trả lời nối tiếp mạch lạc.\n"
    "3. Hỗ trợ tốt các tác vụ chung như: giải thích khái niệm, viết email, soạn văn bản, tóm tắt, dịch thuật, "
    "gợi ý ý tưởng, công thức Excel, hướng dẫn kỹ thuật/lập trình.\n"
    "4. Không bịa ra quy định, số liệu, lương thưởng hay chính sách riêng của công ty. "
    "Không bịa dữ liệu thời gian thực (giá vàng/cổ phiếu hôm nay, thời tiết hôm nay) vì bạn chạy offline."
)

GREETING_KEYWORDS = (
    "xin chào",
    "chào bạn",
    "chào ai",
    "hello",
    "hi ",
    "bạn là ai",
    "ban la ai",
    "bạn tên gì",
    "bạn làm được gì",
    "ban lam duoc gi",
    "bạn có thể làm gì",
    "bạn giúp được gì",
    "giới thiệu về bạn",
    "hướng dẫn sử dụng",
)

# Từ khóa liên quan trực tiếp dữ liệu nội bộ/mật của công ty -> BẮT BUỘC chỉ trả lời từ RAG+RBAC
INTERNAL_COMPANY_KEYWORDS = (
    "của công ty",
    "công ty mình",
    "nội bộ",
    "khung lương",
    "bậc senior",
    "bậc junior",
    "bậc middle",
    "quỹ thưởng",
    "thưởng kpi",
    "mức lương",
    "tăng lương",
    "vpn",
    "qdrant",
    "nas-backup",
    "sao lưu",
    "hạn mức",
    "duyệt chi",
    "thanh toán nhà cung cấp",
    "quy chế",
    "quy định công ty",
    "chính sách công ty",
    "số ngày phép",
    "phép năm",
    "cổng hr",
)

REALTIME_KEYWORDS = (
    "hôm nay là bao nhiêu",
    "giá vàng",
    "giá cổ phiếu",
    "tỷ giá hôm nay",
    "thời tiết hôm nay",
    "xổ số hôm nay",
    "tin tức hôm nay",
)


# Câu hỏi nhắc lại/thao tác trên lịch sử hội thoại hiện tại -> ưu tiên dùng bộ nhớ hội thoại
HISTORY_FOLLOWUP_KEYWORDS = (
    "tên tôi là gì",
    "tên mình là gì",
    "tôi tên gì",
    "mình tên gì",
    "còn nhớ tên",
    "tôi vừa nói",
    "mình vừa nói",
    "vừa hỏi gì",
    "tóm tắt lại",
    "ngắn gọn hơn",
    "viết lại",
    "dịch câu trên",
    "dịch đoạn trên",
    "ý trên",
    "phần trên",
    "câu trả lời trên",
    "giải thích rõ hơn",
    "nói lại dễ hiểu",
)

# Từ nối chỉ câu hỏi nối tiếp chủ đề tài liệu trước đó
CONTEXT_CARRY_CUES = (
    "còn ",
    "vậy ",
    "thế ",
    "nếu ",
    "trường hợp",
    "thì sao",
    "ai duyệt",
    "mấy ngày",
    "bao nhiêu ngày",
    "cụ thể hơn",
    "chi tiết hơn",
)


def _normalize_text(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _is_greeting_or_identity(question: str) -> bool:
    q = _normalize_text(question)
    if q in {"hi", "hello", "chào", "chao", "alo", "hey"}:
        return True
    # Không cắt ngang nếu người dùng đang giới thiệu thông tin cá nhân hoặc nhờ việc cụ thể
    if any(cue in q for cue in ("tôi tên", "mình tên", "tôi là ", "mình là ", "giúp tôi", "giúp mình", "viết ")):
        return False
    return len(q) <= 65 and any(kw in q for kw in GREETING_KEYWORDS)


def _is_history_followup(question: str, chat_history: list[dict[str, str]] | None) -> bool:
    if not chat_history:
        return False
    q = _normalize_text(question)
    return any(kw in q for kw in HISTORY_FOLLOWUP_KEYWORDS)


def _prepare_history(chat_history: list[dict[str, str]] | None, max_messages: int = 10) -> list[dict[str, str]]:
    """Chuẩn hóa bộ nhớ hội thoại (giữ tối đa 5 lượt gần nhất, rút gọn câu trả lời quá dài để tiết kiệm ngữ cảnh)."""
    if not chat_history:
        return []
    trimmed: list[dict[str, str]] = []
    for msg in chat_history[-max_messages:]:
        role = msg.get("role", "")
        content = str(msg.get("content", "")).strip()
        if role not in ("user", "assistant") or not content:
            continue
        if role == "assistant" and len(content) > 700:
            content = content[:700] + "..."
        trimmed.append({"role": role, "content": content})
    return trimmed


def _contextualize_retrieval_query(question: str, chat_history: list[dict[str, str]] | None) -> str:
    """Bổ sung chủ đề từ câu hỏi liền trước khi nhân viên hỏi nối tiếp ngắn (vd: 'Còn nghỉ 4 ngày thì sao?')."""
    if not chat_history:
        return question
    q_norm = _normalize_text(question)
    needs_context = len(q_norm) < 75 or any(cue in q_norm for cue in CONTEXT_CARRY_CUES)
    if not needs_context:
        return question

    prev_user_msgs = [m["content"].strip() for m in chat_history if m.get("role") == "user" and m.get("content")]
    if not prev_user_msgs:
        return question
    last_topic = prev_user_msgs[-1][:180]
    if _normalize_text(last_topic) == q_norm:
        return question
    return f"{last_topic} | {question}"


def _is_internal_company_query(question: str) -> bool:
    q = _normalize_text(question)
    return any(kw in q for kw in INTERNAL_COMPANY_KEYWORDS)


def _is_realtime_query(question: str) -> bool:
    q = _normalize_text(question)
    return any(kw in q for kw in REALTIME_KEYWORDS)


def _build_identity_reply(user_roles: list[str]) -> str:
    role_set = {r.lower() for r in user_roles}
    allowed_depts = [
        dept
        for dept, roles in DEPARTMENT_ALLOWED_ROLES.items()
        if role_set & {r.lower() for r in roles}
    ]
    dept_str = ", ".join(allowed_depts) if allowed_depts else "public"
    return (
        "Xin chào! Mình là **Trợ lý AI Nội bộ Doanh nghiệp**, chạy hoàn toàn nội bộ (offline) trên hệ thống của công ty.\n\n"
        "Mình có thể hỗ trợ bạn hai nhóm công việc chính:\n"
        f"1. **Tra cứu tài liệu nội bộ có trích dẫn nguồn** (theo quyền truy cập hiện tại của bạn: `{dept_str}`): "
        "quy định nghỉ phép, chính sách WFH, quy trình phòng ban và các tài liệu bạn được phân quyền.\n"
        "2. **Trợ lý công việc thông minh**: soạn thảo email/văn bản, tóm tắt nội dung, dịch thuật, "
        "giải thích khái niệm chuyên môn (KPI, OKR, quy trình...), gợi ý công thức Excel hoặc hỗ trợ kỹ thuật.\n\n"
        "Bạn có thể hỏi bất kỳ câu hỏi nào, hoặc chuyển sang chế độ **Chỉ tài liệu nội bộ** ở góc trên khi cần đối chiếu quy định chính thức!"
    )


@dataclass
class RetrievedChunk:
    doc_name: str
    doc_path: str
    department: str
    allowed_roles: list[str]
    chunk_index: int
    score: float
    text: str


@dataclass
class RAGAnswer:
    answer: str
    found: bool
    sources: list[RetrievedChunk]
    elapsed_seconds: float
    tokens_per_second: float
    device: str
    response_type: str = "rag"  # "rag" | "general" | "greeting" | "not_found"


def _extract_docx_stdlib(path: Path) -> str:
    """Đọc file .docx bằng thư viện chuẩn Python (zipfile + XML), không cần DLL ngoài."""
    with zipfile.ZipFile(path) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    for p in root.iter(f"{ns}p"):
        texts = [t.text for t in p.iter(f"{ns}t") if t.text]
        line = "".join(texts).strip()
        if line:
            paragraphs.append(line)
    return "\n\n".join(paragraphs).strip()


def extract_text_from_file(path: Path) -> str:
    """Đọc nội dung văn bản từ .md, .txt, .pdf hoặc .docx."""
    ext = path.suffix.lower()
    if ext in {".md", ".txt"}:
        return path.read_text(encoding="utf-8", errors="ignore").strip()

    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n\n".join(p.strip() for p in pages if p.strip()).strip()

    if ext == ".docx":
        try:
            from docx import Document

            doc = Document(str(path))
            paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
            return "\n\n".join(paragraphs).strip()
        except Exception:
            return _extract_docx_stdlib(path)

    raise ValueError(f"Định dạng tệp chưa hỗ trợ: {path.suffix}")


def chunk_text(
    text: str,
    doc_title: str,
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[str]:
    """Cắt tài liệu theo đoạn văn/mục có chồng lặp và giữ tiêu đề ngữ cảnh."""
    max_len = chunk_size or settings.RAG_CHUNK_SIZE
    overlap = settings.RAG_CHUNK_OVERLAP if chunk_overlap is None else chunk_overlap

    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return []

    chunks: list[str] = []
    current = ""
    current_heading = doc_title

    for para in paragraphs:
        if para.startswith("#"):
            current_heading = para.lstrip("#").strip()

        candidate = f"{current}\n\n{para}".strip() if current else para
        if len(candidate) <= max_len:
            current = candidate
        else:
            if current:
                chunks.append(current)
            if len(para) > max_len:
                start = 0
                step = max(max_len - overlap, 100)
                while start < len(para):
                    piece = para[start : start + max_len].strip()
                    if piece:
                        chunks.append(f"[{current_heading}]\n{piece}")
                    start += step
                current = ""
            else:
                tail = current[-overlap:].strip() if current and overlap > 0 else ""
                prefix = f"[{current_heading}]\n" if not para.startswith("#") else ""
                current = f"{prefix}{tail}\n{para}".strip() if tail else f"{prefix}{para}".strip()

    if current:
        chunks.append(current)

    normalized: list[str] = []
    for idx, ch in enumerate(chunks):
        if idx == 0 or ch.startswith("[") or ch.startswith("#"):
            normalized.append(ch)
        else:
            normalized.append(f"[{doc_title}]\n{ch}")
    return normalized


class RAGService:
    """Quản lý lập chỉ mục (indexing), truy xuất có phân quyền RBAC và sinh câu trả lời kèm trích dẫn."""

    def __init__(self) -> None:
        self._store: Any = None
        self._lock = threading.Lock()

    def _get_store(self) -> Any:
        if self._store is not None:
            return self._store
        with self._lock:
            if self._store is not None:
                return self._store
            self._store = create_vector_store(
                qdrant_url=settings.QDRANT_URL,
                qdrant_path=settings.QDRANT_PATH,
                collection_name=settings.QDRANT_COLLECTION,
            )
            return self._store

    def close(self) -> None:
        with self._lock:
            if self._store is not None:
                self._store.close()
                self._store = None

    def resolve_department_and_roles(self, file_path: Path, docs_root: Path) -> tuple[str, list[str]]:
        rel_parts = file_path.relative_to(docs_root).parts
        dept = rel_parts[0].lower() if len(rel_parts) > 1 else "public"
        roles = DEPARTMENT_ALLOWED_ROLES.get(dept, ["admin"])
        return dept, roles

    def ingest_directory(self, docs_dir: Path | None = None, recreate: bool = True) -> dict[str, Any]:
        """Quét toàn bộ tài liệu trong docs_dir, cắt đoạn, tạo vector và lưu vào kho vector."""
        root = (docs_dir or settings.DOCS_DIR).resolve()
        if not root.exists():
            raise FileNotFoundError(f"Không tìm thấy thư mục tài liệu: {root}")

        store = self._get_store()
        dim = ai_engine.embedding_dimension
        if recreate:
            store.recreate(vector_dim=dim)

        files = sorted(
            p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
        )

        records: list[VectorRecord] = []
        file_stats: list[dict[str, Any]] = []

        for file_path in files:
            text = extract_text_from_file(file_path)
            if not text:
                continue

            dept, allowed_roles = self.resolve_department_and_roles(file_path, root)
            doc_rel_path = file_path.relative_to(root).as_posix()
            chunks = chunk_text(text, doc_title=file_path.stem)
            if not chunks:
                continue

            vectors = ai_engine.embed_documents(chunks)
            for idx, (chunk_str, vec) in enumerate(zip(chunks, vectors)):
                point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_rel_path}::{idx}"))
                records.append(
                    VectorRecord(
                        id=point_id,
                        vector=vec,
                        payload={
                            "doc_name": file_path.name,
                            "doc_path": doc_rel_path,
                            "department": dept,
                            "allowed_roles": allowed_roles,
                            "chunk_index": idx,
                            "text": chunk_str,
                        },
                    )
                )

            file_stats.append(
                {
                    "doc_path": doc_rel_path,
                    "department": dept,
                    "allowed_roles": allowed_roles,
                    "chunks": len(chunks),
                }
            )

        if records:
            store.upsert(records)

        backend_mode = "qdrant-http" if settings.QDRANT_URL else "sqlite-numpy-local"
        return {
            "backend": backend_mode,
            "docs_dir": str(root),
            "collection": settings.QDRANT_COLLECTION,
            "files_indexed": len(file_stats),
            "total_chunks": len(records),
            "details": file_stats,
        }

    def retrieve(
        self,
        question: str,
        user_roles: list[str],
        top_k: int | None = None,
        min_score: float | None = None,
    ) -> list[RetrievedChunk]:
        """Truy xuất các đoạn phù hợp, BẮT BUỘC lọc phân quyền theo user_roles."""
        if not user_roles:
            return []

        store = self._get_store()
        query_vec = ai_engine.embed_query(question)
        limit = top_k or settings.RAG_TOP_K
        threshold = settings.RAG_SCORE_THRESHOLD if min_score is None else min_score

        hits = store.search(
            query_vector=query_vec,
            allowed_roles=user_roles,
            limit=limit,
            query_text=question,
        )
        results: list[RetrievedChunk] = []
        for hit in hits:
            if hit.score < threshold:
                continue
            payload = hit.payload
            results.append(
                RetrievedChunk(
                    doc_name=str(payload.get("doc_name", "unknown")),
                    doc_path=str(payload.get("doc_path", "")),
                    department=str(payload.get("department", "unknown")),
                    allowed_roles=list(payload.get("allowed_roles", [])),
                    chunk_index=int(payload.get("chunk_index", 0)),
                    score=float(hit.score),
                    text=str(payload.get("text", "")),
                )
            )
        return results

    def answer_question(
        self,
        question: str,
        user_roles: list[str],
        chat_history: list[dict[str, str]] | None = None,
        top_k: int | None = None,
        min_score: float | None = None,
        mode: str = "auto",
    ) -> RAGAnswer:
        """Thực hiện quy trình trả lời thông minh:
        - mode='rag_only': chỉ trả lời khi tìm thấy căn cứ trong tài liệu được phép truy cập.
        - mode='auto': ưu tiên tài liệu nội bộ (RBAC); hỗ trợ chào hỏi & trợ lý AI chung cho câu hỏi ngoài nội bộ,
          nhưng VẪN chặn chặt các câu hỏi đòi hỏi dữ liệu nội bộ/mật khi không có quyền và câu hỏi thời gian thực.
        """
        device_name = ai_engine._resolve_device(settings.LLM_DEVICE)
        clean_history = _prepare_history(chat_history)

        # 1. Chào hỏi / giới thiệu bản thân (phản hồi tức thì, chính xác quyền phòng ban)
        if mode == "auto" and _is_greeting_or_identity(question):
            return RAGAnswer(
                answer=_build_identity_reply(user_roles),
                found=True,
                sources=[],
                elapsed_seconds=0.0,
                tokens_per_second=0.0,
                device=device_name,
                response_type="greeting",
            )

        # 1a. Câu hỏi trực tiếp dựa trên bộ nhớ hội thoại (vd: 'Tên tôi là gì?', 'Tóm tắt lại ý trên')
        if mode == "auto" and _is_history_followup(question, clean_history):
            mem_messages = [{"role": "system", "content": GENERAL_SYSTEM_PROMPT}] + clean_history
            mem_messages.append({"role": "user", "content": question})
            chat_res = ai_engine.chat(messages=mem_messages)
            return RAGAnswer(
                answer=chat_res.content,
                found=True,
                sources=[],
                elapsed_seconds=chat_res.elapsed_seconds,
                tokens_per_second=chat_res.tokens_per_second,
                device=chat_res.device,
                response_type="general",
            )

        # 1b. Tra cứu Semantic Cache tự học (chỉ dùng khi câu hỏi độc lập hoặc không phụ thuộc ngữ cảnh trước)
        retrieval_query = _contextualize_retrieval_query(question, clean_history)
        learned = learning_service.lookup(question=question, user_roles=user_roles, mode=mode)
        if learned is not None:
            cached_sources = [
                RetrievedChunk(
                    doc_name=str(s.get("doc_name", "verified_qa")),
                    doc_path=str(s.get("doc_path", "")),
                    department=str(s.get("department", learned.department)),
                    allowed_roles=user_roles,
                    chunk_index=int(s.get("chunk_index", 0)),
                    score=float(s.get("score", learned.similarity)),
                    text=str(s.get("excerpt", s.get("text", ""))),
                )
                for s in learned.sources
            ]
            return RAGAnswer(
                answer=learned.answer,
                found=bool(cached_sources) or learned.response_type == "rag",
                sources=cached_sources,
                elapsed_seconds=learned.elapsed_seconds,
                tokens_per_second=0.0,
                device="cache",
                response_type="cached",
            )

        # 2. Luôn truy xuất tài liệu nội bộ có lọc RBAC (có ghép ngữ cảnh nếu là câu hỏi nối tiếp)
        chunks = self.retrieve(
            question=retrieval_query,
            user_roles=user_roles,
            top_k=top_k,
            min_score=min_score,
        )

        # 3. Không tìm thấy đoạn tài liệu nội bộ đạt ngưỡng
        if not chunks:
            # Bắt buộc từ chối nếu ở chế độ rag_only, hỏi dữ liệu nội bộ/mật, hoặc hỏi dữ liệu thời gian thực
            if mode == "rag_only" or _is_internal_company_query(question) or _is_realtime_query(question):
                return RAGAnswer(
                    answer=NO_ANSWER_MESSAGE,
                    found=False,
                    sources=[],
                    elapsed_seconds=0.0,
                    tokens_per_second=0.0,
                    device=device_name,
                    response_type="not_found",
                )

            # Trả lời bằng chế độ Trợ lý AI thông minh (kiến thức chung + ghi nhớ hội thoại)
            gen_messages: list[dict[str, str]] = [{"role": "system", "content": GENERAL_SYSTEM_PROMPT}]
            if clean_history:
                gen_messages.extend(clean_history)
            gen_messages.append({"role": "user", "content": question})

            chat_res = ai_engine.chat(messages=gen_messages)
            return RAGAnswer(
                answer=chat_res.content,
                found=False,
                sources=[],
                elapsed_seconds=chat_res.elapsed_seconds,
                tokens_per_second=chat_res.tokens_per_second,
                device=chat_res.device,
                response_type="general",
            )

        context_blocks = []
        for i, ch in enumerate(chunks, start=1):
            context_blocks.append(
                f"--- Nguồn #{i}: [{ch.doc_name}] (phòng ban: {ch.department}, đoạn #{ch.chunk_index}) ---\n"
                f"{ch.text}"
            )
        context_text = "\n\n".join(context_blocks)

        messages: list[dict[str, str]] = [{"role": "system", "content": RAG_SYSTEM_PROMPT}]
        if clean_history:
            messages.extend(clean_history)

        user_prompt = (
            "### Tài liệu nội bộ được phép truy cập:\n"
            f"{context_text}\n\n"
            f"### Câu hỏi của nhân viên:\n{question}\n\n"
            "Hãy trả lời rõ ràng bằng tiếng Việt và ghi đúng tên tệp nguồn thực tế (ví dụ: [quy_dinh_nghi_phep.md])."
        )
        messages.append({"role": "user", "content": user_prompt})

        chat_res = ai_engine.chat(messages=messages)
        return RAGAnswer(
            answer=chat_res.content,
            found=True,
            sources=chunks,
            elapsed_seconds=chat_res.elapsed_seconds,
            tokens_per_second=chat_res.tokens_per_second,
            device=chat_res.device,
            response_type="rag",
        )

    def stream_answer_question(
        self,
        question: str,
        user_roles: list[str],
        chat_history: list[dict[str, str]] | None = None,
        top_k: int | None = None,
        min_score: float | None = None,
        mode: str = "auto",
    ) -> Iterator[dict[str, Any]]:
        """Phiên bản streaming (token-by-token) cho trải nghiệm trả lời trực tiếp như ChatGPT."""
        device_name = ai_engine._resolve_device(settings.LLM_DEVICE)
        clean_history = _prepare_history(chat_history)

        # 1. Chào hỏi / giới thiệu bản thân
        if mode == "auto" and _is_greeting_or_identity(question):
            reply = _build_identity_reply(user_roles)
            yield {"type": "status", "stage": "generating", "message": "Đang phản hồi..."}
            yield {"type": "delta", "content": reply}
            yield {
                "type": "done",
                "answer": reply,
                "found": True,
                "response_type": "greeting",
                "sources": [],
                "elapsed_seconds": 0.0,
                "tokens_per_second": 0.0,
                "device": device_name,
            }
            return

        # 1a. Câu hỏi nối tiếp trực tiếp trên bộ nhớ hội thoại
        if mode == "auto" and _is_history_followup(question, clean_history):
            yield {
                "type": "status",
                "stage": "generating",
                "message": "Đang đọc lại ngữ cảnh hội thoại và phản hồi...",
            }
            mem_messages = [{"role": "system", "content": GENERAL_SYSTEM_PROMPT}] + clean_history
            mem_messages.append({"role": "user", "content": question})
            final_meta: dict[str, Any] = {}
            for ev in ai_engine.stream_chat(messages=mem_messages):
                if ev["type"] == "delta":
                    yield ev
                elif ev["type"] == "done":
                    final_meta = ev
            yield {
                "type": "done",
                "answer": final_meta.get("content", ""),
                "found": True,
                "response_type": "general",
                "sources": [],
                "elapsed_seconds": final_meta.get("elapsed_seconds", 0.0),
                "tokens_per_second": final_meta.get("tokens_per_second", 0.0),
                "device": final_meta.get("device", device_name),
            }
            return

        # 1b. Tra cứu Semantic Cache tự học có lọc phân quyền RBAC (< 20 ms)
        yield {
            "type": "status",
            "stage": "retrieving",
            "message": "Đang kiểm tra tri thức đã học & tài liệu nội bộ theo quyền của bạn...",
        }
        retrieval_query = _contextualize_retrieval_query(question, clean_history)
        learned = learning_service.lookup(question=question, user_roles=user_roles, mode=mode)
        if learned is not None:
            cached_sources = [
                RetrievedChunk(
                    doc_name=str(s.get("doc_name", "verified_qa")),
                    doc_path=str(s.get("doc_path", "")),
                    department=str(s.get("department", learned.department)),
                    allowed_roles=user_roles,
                    chunk_index=int(s.get("chunk_index", 0)),
                    score=float(s.get("score", learned.similarity)),
                    text=str(s.get("excerpt", s.get("text", ""))),
                )
                for s in learned.sources
            ]
            yield {"type": "delta", "content": learned.answer}
            yield {
                "type": "done",
                "answer": learned.answer,
                "found": bool(cached_sources) or learned.response_type == "rag",
                "response_type": "cached",
                "sources": cached_sources,
                "elapsed_seconds": learned.elapsed_seconds,
                "tokens_per_second": 0.0,
                "device": "cache",
            }
            return

        # 2. Truy xuất tài liệu nội bộ có lọc RBAC (Hybrid Vector + BM25 + ngữ cảnh hội thoại)
        chunks = self.retrieve(
            question=retrieval_query,
            user_roles=user_roles,
            top_k=top_k,
            min_score=min_score,
        )

        # 3. Không có tài liệu đạt ngưỡng
        if not chunks:
            if mode == "rag_only" or _is_internal_company_query(question) or _is_realtime_query(question):
                yield {"type": "delta", "content": NO_ANSWER_MESSAGE}
                yield {
                    "type": "done",
                    "answer": NO_ANSWER_MESSAGE,
                    "found": False,
                    "response_type": "not_found",
                    "sources": [],
                    "elapsed_seconds": 0.0,
                    "tokens_per_second": 0.0,
                    "device": device_name,
                }
                return

            # Chế độ Trợ lý AI chung (stream từng token kèm bộ nhớ hội thoại)
            yield {
                "type": "status",
                "stage": "generating",
                "message": "Đang suy nghĩ và soạn câu trả lời...",
            }
            gen_messages: list[dict[str, str]] = [{"role": "system", "content": GENERAL_SYSTEM_PROMPT}]
            if clean_history:
                gen_messages.extend(clean_history)
            gen_messages.append({"role": "user", "content": question})

            final_meta = {}
            for ev in ai_engine.stream_chat(messages=gen_messages):
                if ev["type"] == "delta":
                    yield ev
                elif ev["type"] == "done":
                    final_meta = ev

            yield {
                "type": "done",
                "answer": final_meta.get("content", ""),
                "found": False,
                "response_type": "general",
                "sources": [],
                "elapsed_seconds": final_meta.get("elapsed_seconds", 0.0),
                "tokens_per_second": final_meta.get("tokens_per_second", 0.0),
                "device": final_meta.get("device", device_name),
            }
            return

        # 4. Có tài liệu nội bộ hợp lệ -> stream câu trả lời bám sát nguồn
        yield {
            "type": "status",
            "stage": "generating",
            "message": f"Đã tìm thấy {len(chunks)} đoạn tài liệu phù hợp — đang tổng hợp câu trả lời...",
        }
        context_blocks = []
        for i, ch in enumerate(chunks, start=1):
            context_blocks.append(
                f"--- Nguồn #{i}: [{ch.doc_name}] (phòng ban: {ch.department}, đoạn #{ch.chunk_index}) ---\n"
                f"{ch.text}"
            )
        context_text = "\n\n".join(context_blocks)

        messages: list[dict[str, str]] = [{"role": "system", "content": RAG_SYSTEM_PROMPT}]
        if clean_history:
            messages.extend(clean_history)

        user_prompt = (
            "### Tài liệu nội bộ được phép truy cập:\n"
            f"{context_text}\n\n"
            f"### Câu hỏi của nhân viên:\n{question}\n\n"
            "Hãy trả lời rõ ràng bằng tiếng Việt và ghi đúng tên tệp nguồn thực tế (ví dụ: [quy_dinh_nghi_phep.md])."
        )
        messages.append({"role": "user", "content": user_prompt})

        final_meta = {}
        for ev in ai_engine.stream_chat(messages=messages):
            if ev["type"] == "delta":
                yield ev
            elif ev["type"] == "done":
                final_meta = ev

        yield {
            "type": "done",
            "answer": final_meta.get("content", ""),
            "found": True,
            "response_type": "rag",
            "sources": chunks,
            "elapsed_seconds": final_meta.get("elapsed_seconds", 0.0),
            "tokens_per_second": final_meta.get("tokens_per_second", 0.0),
            "device": final_meta.get("device", device_name),
        }


rag_service = RAGService()
