"""FastAPI backend cho Trợ lý AI nội bộ doanh nghiệp (nhúng model trực tiếp + RAG + RBAC + SQLite)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import logging
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Literal

import anyio
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.auth import (
    create_access_token,
    decode_access_token,
    is_weak_jwt_secret,
    login_rate_limiter,
    validate_password_strength,
)
from app.config import settings
from app.db import UserRecord, db
from app.learning import learning_service
from app.queue_guard import LLMQueueGuard, QueueFullError
from app.rag import DEPARTMENT_ALLOWED_ROLES, SUPPORTED_EXTENSIONS, rag_service

# Chỉ ghi log siêu dữ liệu hệ thống, tuyệt đối không ghi nội dung nhạy cảm của câu hỏi/trả lời
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("ai_assistant")

STATIC_DIR = Path(__file__).resolve().parent / "static"
bearer_scheme = HTTPBearer(auto_error=False)
queue_guard = LLMQueueGuard(
    max_concurrent=settings.MAX_CONCURRENT_LLM_REQUESTS,
    max_queue_size=settings.MAX_QUEUE_SIZE,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    del app
    if not settings.DEMO_MODE and is_weak_jwt_secret(settings.JWT_SECRET_KEY):
        logger.warning(
            "CANH BAO BAO MAT: JWT_SECRET_KEY dang yeu hoac dung gia tri mac dinh. "
            "Hay tao khoa ngau nhien >= 32 ky tu trong .env truoc khi trien khai!"
        )
    store = rag_service._get_store()
    if store.count() == 0 and settings.DOCS_DIR.exists():
        logger.info("Kho vector dang trong, tu dong lap chi muc tu %s...", settings.DOCS_DIR)
        stats = await anyio.to_thread.run_sync(lambda: rag_service.ingest_directory(recreate=True))
        logger.info("Da lap chi muc %s tep (%s doan).", stats["files_indexed"], stats["total_chunks"])
    yield
    rag_service.close()


app = FastAPI(
    title="Trợ lý AI Nội bộ Doanh nghiệp",
    version="1.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    return response

STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# ------------------------------------------------------------------
# Pydantic Schemas
# ------------------------------------------------------------------
class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class UserPublic(BaseModel):
    id: int
    username: str
    full_name: str
    department: str
    roles: list[str]
    must_change_password: bool = False


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class UserStatusRequest(BaseModel):
    is_active: bool


class AdminResetPasswordRequest(BaseModel):
    new_password: str = Field(..., min_length=8, max_length=128)
    must_change_password: bool = True


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserPublic


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    conversation_id: int | None = None
    mode: Literal["auto", "rag_only"] = "auto"


class SourceItem(BaseModel):
    doc_name: str
    doc_path: str
    department: str
    chunk_index: int
    score: float
    excerpt: str


class ChatResponse(BaseModel):
    conversation_id: int
    message_id: int
    answer: str
    found: bool
    response_type: str = "rag"
    sources: list[SourceItem]
    elapsed_seconds: float
    tokens_per_second: float
    device: str


class FeedbackRequest(BaseModel):
    feedback: int = Field(..., description="1 = hữu ích, -1 = chưa chính xác")
    note: str | None = Field(default=None, max_length=500)


class CreateUserRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    full_name: str = Field(..., min_length=2, max_length=120)
    department: str = Field(..., min_length=2, max_length=32)
    roles: list[str] = Field(default_factory=lambda: ["employee"])
    password: str = Field(..., min_length=8, max_length=128)


class CreateConversationRequest(BaseModel):
    title: str = Field(default="Cuộc trò chuyện mới", max_length=80)


class TeachQARequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)
    corrected_answer: str = Field(..., min_length=5, max_length=4000)
    department: Literal["public", "hr", "it", "finance"] = "public"
    resolve_message_id: int | None = None


# ------------------------------------------------------------------
# Auth & RBAC Dependencies
# ------------------------------------------------------------------
def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> UserRecord:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Vui lòng đăng nhập để sử dụng hệ thống.",
        )
    payload = decode_access_token(credentials.credentials)
    if payload is None or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Phiên đăng nhập không hợp lệ hoặc đã hết hạn.",
        )
    user = db.get_user_by_id(int(payload["sub"]))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tài khoản không tồn tại hoặc đã bị khóa.",
        )
    return user


def require_admin(user: UserRecord = Depends(get_current_user)) -> UserRecord:
    if "admin" not in user.roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chức năng này chỉ dành cho Quản trị viên (admin).",
        )
    return user


def _user_to_public(user: UserRecord) -> UserPublic:
    return UserPublic(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        department=user.department,
        roles=user.roles,
        must_change_password=user.must_change_password,
    )


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _safe_doc_filename(raw_name: str) -> str:
    base = Path(raw_name or "").name.strip()
    if not base or base in {".", ".."} or ".." in raw_name.replace("\\", "/").split("/"):
        raise ValueError("Tên tệp không hợp lệ.")
    cleaned = _UNSAFE_FILENAME_RE.sub("_", base).strip(". ")
    if not cleaned:
        raise ValueError("Tên tệp không hợp lệ.")
    ext = Path(cleaned).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Định dạng '{ext or 'không có'}' không được hỗ trợ. Chỉ chấp nhận: {', '.join(sorted(SUPPORTED_EXTENSIONS))}."
        )
    return cleaned


def _allowed_departments_for_roles(user_roles: list[str]) -> list[str]:
    role_set = {r.lower() for r in user_roles}
    return [
        dept
        for dept, allowed in DEPARTMENT_ALLOWED_ROLES.items()
        if role_set & {r.lower() for r in allowed}
    ]


# ------------------------------------------------------------------
# Web UI & Health
# ------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Không tìm thấy giao diện web.")
    return FileResponse(str(index_file))


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    store = rag_service._get_store()
    return {
        "status": "ok",
        "offline_mode": settings.OFFLINE_MODE,
        "demo_mode": settings.DEMO_MODE,
        "max_upload_mb": settings.MAX_UPLOAD_MB,
        "llm_model": settings.LLM_MODEL_ID,
        "embed_model": settings.EMBED_MODEL_ID,
        "vector_backend": "qdrant-http" if settings.QDRANT_URL else "sqlite-numpy-local",
        "indexed_chunks": store.count(),
        "queue": queue_guard.status(),
    }


# ------------------------------------------------------------------
# Auth Endpoints
# ------------------------------------------------------------------
@app.post("/api/auth/login", response_model=LoginResponse)
def login(req: LoginRequest, request: Request) -> LoginResponse:
    ip = _client_ip(request)
    clean_username = req.username.strip().lower()
    retry_after = login_rate_limiter.retry_after_seconds(ip, clean_username)
    if retry_after > 0:
        logger.warning("Chan dang nhap do vuot gioi han sai: user=%s ip=%s", clean_username, ip)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Bạn đã nhập sai quá nhiều lần. Vui lòng thử lại sau {retry_after} giây.",
            headers={"Retry-After": str(retry_after)},
        )

    user = db.authenticate_user(req.username, req.password)
    if user is None:
        login_rate_limiter.record_failure(ip, clean_username)
        logger.warning("Dang nhap that bai cho tai khoan=%s ip=%s", clean_username, ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tên đăng nhập hoặc mật khẩu không đúng.",
        )

    login_rate_limiter.record_success(ip, clean_username)
    token = create_access_token({"sub": str(user.id), "username": user.username, "roles": user.roles})
    logger.info("Dang nhap thanh cong: user_id=%s roles=%s", user.id, user.roles)
    return LoginResponse(access_token=token, user=_user_to_public(user))


@app.post("/api/auth/change-password")
def change_password(
    req: ChangePasswordRequest,
    current_user: UserRecord = Depends(get_current_user),
) -> dict[str, Any]:
    if req.old_password == req.new_password:
        raise HTTPException(status_code=400, detail="Mật khẩu mới phải khác mật khẩu hiện tại.")
    weak_err = validate_password_strength(req.new_password)
    if weak_err:
        raise HTTPException(status_code=400, detail=weak_err)

    ok = db.change_password(current_user.id, req.old_password, req.new_password)
    if not ok:
        raise HTTPException(status_code=400, detail="Mật khẩu hiện tại không đúng.")
    logger.info("Nguoi dung user_id=%s da doi mat khau thanh cong", current_user.id)
    return {"changed": True}


@app.get("/api/auth/me")
def get_me(current_user: UserRecord = Depends(get_current_user)) -> dict[str, Any]:
    return {
        **_user_to_public(current_user).model_dump(),
        "allowed_departments": _allowed_departments_for_roles(current_user.roles),
    }


# ------------------------------------------------------------------
# Authorized Documents Listing
# ------------------------------------------------------------------
@app.get("/api/docs")
def list_authorized_docs(current_user: UserRecord = Depends(get_current_user)) -> dict[str, Any]:
    """Chỉ liệt kê tài liệu trong những phòng ban tài khoản hiện tại được phép truy cập."""
    allowed_depts = set(_allowed_departments_for_roles(current_user.roles))
    docs: list[dict[str, str]] = []
    if settings.DOCS_DIR.exists():
        for file_path in sorted(settings.DOCS_DIR.rglob("*")):
            if not file_path.is_file() or file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            dept, _ = rag_service.resolve_department_and_roles(file_path, settings.DOCS_DIR)
            if dept in allowed_depts:
                docs.append(
                    {
                        "name": file_path.name,
                        "path": file_path.relative_to(settings.DOCS_DIR).as_posix(),
                        "department": dept,
                    }
                )
    return {"allowed_departments": sorted(allowed_depts), "documents": docs}


# ------------------------------------------------------------------
# Conversations & History (cách ly theo user_id)
# ------------------------------------------------------------------
@app.get("/api/conversations")
def list_conversations(current_user: UserRecord = Depends(get_current_user)) -> dict[str, Any]:
    return {"conversations": db.list_conversations(current_user.id)}


@app.post("/api/conversations", status_code=status.HTTP_201_CREATED)
def create_conversation(
    req: CreateConversationRequest,
    current_user: UserRecord = Depends(get_current_user),
) -> dict[str, Any]:
    return db.create_conversation(current_user.id, req.title)


@app.get("/api/conversations/{conversation_id}/messages")
def get_conversation_messages(
    conversation_id: int,
    current_user: UserRecord = Depends(get_current_user),
) -> dict[str, Any]:
    conv = db.get_conversation_for_user(conversation_id, current_user.id)
    if conv is None:
        raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện.")
    return {"conversation": conv, "messages": db.get_messages(conversation_id, current_user.id)}


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: int,
    current_user: UserRecord = Depends(get_current_user),
) -> dict[str, bool]:
    deleted = db.delete_conversation_for_user(conversation_id, current_user.id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện.")
    return {"deleted": True}


# ------------------------------------------------------------------
# RAG Chat + Queue Guard + Feedback
# ------------------------------------------------------------------
@app.post("/api/chat", response_model=ChatResponse)
async def chat_with_rag(
    req: ChatRequest,
    current_user: UserRecord = Depends(get_current_user),
) -> ChatResponse:
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Câu hỏi không được để trống.")

    if req.conversation_id is not None:
        conv = db.get_conversation_for_user(req.conversation_id, current_user.id)
        if conv is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện.")
        conv_id = int(conv["id"])
    else:
        title = question[:60] + ("..." if len(question) > 60 else "")
        conv = db.create_conversation(current_user.id, title=title)
        conv_id = int(conv["id"])

    # Lấy tối đa 10 tin nhắn gần nhất (5 lượt hỏi-đáp) để AI ghi nhớ mạch hội thoại tốt
    previous_msgs = db.get_messages(conv_id, current_user.id)
    history = [{"role": m["role"], "content": m["content"]} for m in previous_msgs[-10:]]

    # Lưu tin nhắn câu hỏi của nhân viên
    db.add_message(conversation_id=conv_id, user_id=current_user.id, role="user", content=question)

    try:
        async with queue_guard.acquire():
            # QUAN TRỌNG: luôn dùng roles từ server (current_user.roles), tuyệt đối không lấy từ client
            rag_res = await anyio.to_thread.run_sync(
                lambda: rag_service.answer_question(
                    question=question,
                    user_roles=current_user.roles,
                    chat_history=history,
                    mode=req.mode,
                )
            )
    except QueueFullError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc

    sources_payload = [
        SourceItem(
            doc_name=s.doc_name,
            doc_path=s.doc_path,
            department=s.department,
            chunk_index=s.chunk_index,
            score=round(s.score, 4),
            excerpt=s.text[:400],
        )
        for s in rag_res.sources
    ]

    assistant_msg_id = db.add_message(
        conversation_id=conv_id,
        user_id=current_user.id,
        role="assistant",
        content=rag_res.answer,
        sources=[s.model_dump() for s in sources_payload],
        found=rag_res.found,
        elapsed_seconds=rag_res.elapsed_seconds,
    )

    # Chỉ ghi siêu dữ liệu (không ghi nội dung câu hỏi/trả lời để bảo vệ dữ liệu nội bộ)
    logger.info(
        "RAG chat hoan tat: user_id=%s conv_id=%s found=%s sources=%s elapsed=%.2fs",
        current_user.id,
        conv_id,
        rag_res.found,
        len(sources_payload),
        rag_res.elapsed_seconds,
    )

    return ChatResponse(
        conversation_id=conv_id,
        message_id=assistant_msg_id,
        answer=rag_res.answer,
        found=rag_res.found,
        response_type=rag_res.response_type,
        sources=sources_payload,
        elapsed_seconds=round(rag_res.elapsed_seconds, 2),
        tokens_per_second=round(rag_res.tokens_per_second, 2),
        device=rag_res.device,
    )


def _sse_event(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


@app.post("/api/chat/stream")
async def chat_with_rag_stream(
    req: ChatRequest,
    current_user: UserRecord = Depends(get_current_user),
) -> StreamingResponse:
    """Endpoint SSE trả lời từng token trực tiếp giống ChatGPT (có RBAC + QueueGuard + lưu SQLite)."""
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Câu hỏi không được để trống.")

    if req.conversation_id is not None:
        conv = db.get_conversation_for_user(req.conversation_id, current_user.id)
        if conv is None:
            raise HTTPException(status_code=404, detail="Không tìm thấy cuộc trò chuyện.")
        conv_id = int(conv["id"])
    else:
        title = question[:60] + ("..." if len(question) > 60 else "")
        conv = db.create_conversation(current_user.id, title=title)
        conv_id = int(conv["id"])

    previous_msgs = db.get_messages(conv_id, current_user.id)
    history = [{"role": m["role"], "content": m["content"]} for m in previous_msgs[-10:]]
    db.add_message(conversation_id=conv_id, user_id=current_user.id, role="user", content=question)

    async def event_generator():
        yield _sse_event({"type": "meta", "conversation_id": conv_id})

        if queue_guard.status()["queued"] >= queue_guard.max_queue_size:
            yield _sse_event(
                {
                    "type": "error",
                    "message": "Hệ thống AI đang quá tải, vui lòng thử lại sau ít giây.",
                }
            )
            return

        if queue_guard.status()["active"] >= queue_guard.max_concurrent:
            yield _sse_event(
                {
                    "type": "status",
                    "stage": "queued",
                    "message": "Đang chờ tới lượt xử lý trong hàng đợi...",
                }
            )

        try:
            async with queue_guard.acquire():
                loop = asyncio.get_running_loop()
                ev_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

                def _producer() -> None:
                    try:
                        for ev in rag_service.stream_answer_question(
                            question=question,
                            user_roles=current_user.roles,
                            chat_history=history,
                            mode=req.mode,
                        ):
                            loop.call_soon_threadsafe(ev_queue.put_nowait, ev)
                    except BaseException as exc:
                        loop.call_soon_threadsafe(
                            ev_queue.put_nowait,
                            {"type": "error", "message": f"Lỗi sinh câu trả lời: {exc}"},
                        )
                    finally:
                        loop.call_soon_threadsafe(ev_queue.put_nowait, None)

                threading.Thread(target=_producer, daemon=True).start()

                while True:
                    ev = await ev_queue.get()
                    if ev is None:
                        break
                    if ev["type"] == "done":
                        sources_payload = [
                            SourceItem(
                                doc_name=s.doc_name,
                                doc_path=s.doc_path,
                                department=s.department,
                                chunk_index=s.chunk_index,
                                score=round(s.score, 4),
                                excerpt=s.text[:400],
                            ).model_dump()
                            for s in ev.get("sources", [])
                        ]
                        assistant_msg_id = db.add_message(
                            conversation_id=conv_id,
                            user_id=current_user.id,
                            role="assistant",
                            content=ev.get("answer", ""),
                            sources=sources_payload,
                            found=bool(ev.get("found", False)),
                            elapsed_seconds=float(ev.get("elapsed_seconds", 0.0)),
                        )
                        logger.info(
                            "RAG stream hoan tat: user_id=%s conv_id=%s type=%s sources=%s elapsed=%.2fs",
                            current_user.id,
                            conv_id,
                            ev.get("response_type", "rag"),
                            len(sources_payload),
                            float(ev.get("elapsed_seconds", 0.0)),
                        )
                        yield _sse_event(
                            {
                                "type": "saved",
                                "conversation_id": conv_id,
                                "message_id": assistant_msg_id,
                                "found": bool(ev.get("found", False)),
                                "response_type": ev.get("response_type", "rag"),
                                "sources": sources_payload,
                                "elapsed_seconds": round(float(ev.get("elapsed_seconds", 0.0)), 2),
                                "tokens_per_second": round(float(ev.get("tokens_per_second", 0.0)), 2),
                                "device": ev.get("device", "cpu"),
                            }
                        )
                    else:
                        yield _sse_event(ev)
        except QueueFullError as exc:
            yield _sse_event({"type": "error", "message": str(exc)})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/messages/{message_id}/feedback")
async def submit_feedback(
    message_id: int,
    req: FeedbackRequest,
    current_user: UserRecord = Depends(get_current_user),
) -> dict[str, Any]:
    if req.feedback not in (-1, 1):
        raise HTTPException(status_code=400, detail="Giá trị feedback phải là 1 hoặc -1.")
    ok = db.set_message_feedback(
        message_id=message_id,
        user_id=current_user.id,
        feedback=req.feedback,
        note=req.note,
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy câu trả lời để đánh giá.")

    learned_qa_id: int | None = None
    approval_status: str | None = None
    if req.feedback == 1:
        # Đưa vào hàng chờ Admin duyệt (tránh ai bấm nhầm 👍 làm đầu độc cache dùng chung)
        learned_qa_id = await anyio.to_thread.run_sync(
            lambda: learning_service.learn_from_positive_feedback(
                message_id=message_id,
                user_id=current_user.id,
                username=current_user.username,
            )
        )
        if learned_qa_id is not None:
            approval_status = "pending"
            logger.info("Da tao de xuat Semantic Cache cho duyet: qa_id=%s msg_id=%s", learned_qa_id, message_id)

    return {
        "saved": True,
        "message_id": message_id,
        "feedback": req.feedback,
        "learned_qa_id": learned_qa_id,
        "approval_status": approval_status,
    }


# ------------------------------------------------------------------
# Admin Endpoints (Tài liệu, Reindex, Duyệt Tự học & Quản lý tài khoản)
# ------------------------------------------------------------------
@app.get("/api/admin/docs")
def admin_list_docs(_: UserRecord = Depends(require_admin)) -> dict[str, Any]:
    """Liệt kê toàn bộ tài liệu trong data/docs/ để Admin quản lý."""
    docs: list[dict[str, Any]] = []
    if settings.DOCS_DIR.exists():
        for file_path in sorted(settings.DOCS_DIR.rglob("*")):
            if not file_path.is_file() or file_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            dept, allowed_roles = rag_service.resolve_department_and_roles(file_path, settings.DOCS_DIR)
            stat = file_path.stat()
            docs.append(
                {
                    "name": file_path.name,
                    "path": file_path.relative_to(settings.DOCS_DIR).as_posix(),
                    "department": dept,
                    "allowed_roles": allowed_roles,
                    "size_kb": round(stat.st_size / 1024, 1),
                    "modified_ts": int(stat.st_mtime),
                }
            )
    return {"departments": list(DEPARTMENT_ALLOWED_ROLES.keys()), "documents": docs}


@app.post("/api/admin/docs/upload", status_code=status.HTTP_201_CREATED)
async def admin_upload_doc(
    department: Literal["public", "hr", "it", "finance"] = Form(...),
    auto_reindex: bool = Form(False),
    file: UploadFile = File(...),
    admin_user: UserRecord = Depends(require_admin),
) -> dict[str, Any]:
    """Upload tài liệu nội bộ vào đúng thư mục phòng ban (chống path traversal & giới hạn dung lượng)."""
    try:
        safe_name = _safe_doc_filename(file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    content = await file.read(max_bytes + 1)
    if len(content) == 0:
        raise HTTPException(status_code=400, detail="Tệp tải lên đang rỗng.")
    if len(content) > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Tệp vượt quá dung lượng tối đa {settings.MAX_UPLOAD_MB} MB.",
        )

    docs_root = settings.DOCS_DIR.resolve()
    target_dir = (docs_root / department).resolve()
    if not target_dir.is_relative_to(docs_root):
        raise HTTPException(status_code=400, detail="Phòng ban đích không hợp lệ.")
    target_dir.mkdir(parents=True, exist_ok=True)

    dst_path = (target_dir / safe_name).resolve()
    if not dst_path.is_relative_to(target_dir):
        raise HTTPException(status_code=400, detail="Đường dẫn tệp không hợp lệ.")

    await anyio.to_thread.run_sync(lambda: dst_path.write_bytes(content))
    rel_path = dst_path.relative_to(docs_root).as_posix()
    logger.info("Admin user_id=%s da tai len tai lieu path=%s size=%sB", admin_user.id, rel_path, len(content))

    reindex_stats = None
    if auto_reindex:
        reindex_stats = await anyio.to_thread.run_sync(lambda: rag_service.ingest_directory(recreate=True))
        reindex_stats["cache_invalidated"] = db.invalidate_thumbs_up_rag_cache()

    return {
        "uploaded": True,
        "name": safe_name,
        "path": rel_path,
        "department": department,
        "size_kb": round(len(content) / 1024, 1),
        "reindexed": auto_reindex,
        "reindex_stats": reindex_stats,
    }


@app.delete("/api/admin/docs")
async def admin_delete_doc(
    doc_path: str = Query(..., min_length=1, max_length=300),
    auto_reindex: bool = Query(False),
    admin_user: UserRecord = Depends(require_admin),
) -> dict[str, Any]:
    """Xóa tài liệu nội bộ theo đường dẫn tương đối (kiểm tra chặt không cho thoát khỏi DOCS_DIR)."""
    if ".." in doc_path.replace("\\", "/").split("/"):
        raise HTTPException(status_code=400, detail="Đường dẫn tài liệu không hợp lệ.")
    docs_root = settings.DOCS_DIR.resolve()
    target = (docs_root / doc_path).resolve()
    if not target.is_relative_to(docs_root) or target == docs_root:
        raise HTTPException(status_code=400, detail="Đường dẫn tài liệu nằm ngoài thư mục cho phép.")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp tài liệu để xóa.")

    target.unlink()
    logger.info("Admin user_id=%s da xoa tai lieu path=%s", admin_user.id, doc_path)

    reindex_stats = None
    if auto_reindex:
        reindex_stats = await anyio.to_thread.run_sync(lambda: rag_service.ingest_directory(recreate=True))
        reindex_stats["cache_invalidated"] = db.invalidate_thumbs_up_rag_cache()

    return {"deleted": True, "path": doc_path, "reindexed": auto_reindex, "reindex_stats": reindex_stats}


@app.post("/api/admin/reindex")
async def admin_reindex(admin_user: UserRecord = Depends(require_admin)) -> dict[str, Any]:
    stats = await anyio.to_thread.run_sync(lambda: rag_service.ingest_directory(recreate=True))
    invalidated = db.invalidate_thumbs_up_rag_cache()
    stats["cache_invalidated"] = invalidated
    logger.info(
        "Admin user_id=%s da nap lai tai lieu: %s tep, %s doan (xoa %s cache cu)",
        admin_user.id,
        stats["files_indexed"],
        stats["total_chunks"],
        invalidated,
    )
    return stats


@app.get("/api/admin/learning")
def admin_get_learning_dashboard(_: UserRecord = Depends(require_admin)) -> dict[str, Any]:
    return learning_service.get_dashboard()


@app.post("/api/admin/learning/{qa_id}/approve")
def admin_approve_learned_qa(
    qa_id: int,
    admin_user: UserRecord = Depends(require_admin),
) -> dict[str, Any]:
    ok = learning_service.approve_proposal(qa_id=qa_id, admin_username=admin_user.username)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy đề xuất đang chờ duyệt.")
    logger.info("Admin user_id=%s da duyet Semantic Cache qa_id=%s", admin_user.id, qa_id)
    return {"approved": True, "qa_id": qa_id}


@app.post("/api/admin/learning/{qa_id}/reject")
def admin_reject_learned_qa(
    qa_id: int,
    admin_user: UserRecord = Depends(require_admin),
) -> dict[str, Any]:
    ok = learning_service.reject_proposal(qa_id=qa_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy đề xuất đang chờ duyệt.")
    logger.info("Admin user_id=%s da tu choi Semantic Cache qa_id=%s", admin_user.id, qa_id)
    return {"rejected": True, "qa_id": qa_id}


@app.post("/api/admin/learning/teach", status_code=status.HTTP_201_CREATED)
async def admin_teach_qa(
    req: TeachQARequest,
    admin_user: UserRecord = Depends(require_admin),
) -> dict[str, Any]:
    try:
        qa_id = await anyio.to_thread.run_sync(
            lambda: learning_service.teach_correction(
                question=req.question,
                corrected_answer=req.corrected_answer,
                department=req.department,
                admin_username=admin_user.username,
                resolve_message_id=req.resolve_message_id,
            )
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    logger.info("Admin user_id=%s da day tri thuc moi qa_id=%s dept=%s", admin_user.id, qa_id, req.department)
    return {"saved": True, "qa_id": qa_id, "department": req.department}


@app.delete("/api/admin/learning/{qa_id}")
def admin_delete_learned_qa(
    qa_id: int,
    _: UserRecord = Depends(require_admin),
) -> dict[str, bool]:
    ok = db.deactivate_verified_qa(qa_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy mục tri thức đã học.")
    return {"deleted": True}


@app.get("/api/admin/users")
def admin_list_users(_: UserRecord = Depends(require_admin)) -> dict[str, Any]:
    return {"users": db.list_users()}


@app.post("/api/admin/users", status_code=status.HTTP_201_CREATED)
def admin_create_user(
    req: CreateUserRequest,
    admin_user: UserRecord = Depends(require_admin),
) -> UserPublic:
    weak_err = validate_password_strength(req.password)
    if weak_err:
        raise HTTPException(status_code=400, detail=weak_err)
    try:
        user = db.create_user(
            username=req.username,
            full_name=req.full_name,
            department=req.department,
            roles=req.roles,
            password=req.password,
            must_change_password=True,
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Tên đăng nhập đã tồn tại.") from exc
    logger.info("Admin user_id=%s da tao tai khoan moi username=%s", admin_user.id, user.username)
    return _user_to_public(user)


@app.patch("/api/admin/users/{user_id}/status")
def admin_update_user_status(
    user_id: int,
    req: UserStatusRequest,
    admin_user: UserRecord = Depends(require_admin),
) -> dict[str, Any]:
    if user_id == admin_user.id and not req.is_active:
        raise HTTPException(status_code=400, detail="Không thể tự khóa tài khoản quản trị đang đăng nhập.")
    ok = db.set_user_active(user_id=user_id, is_active=req.is_active)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản.")
    logger.info("Admin user_id=%s da dat trang thai target_user_id=%s is_active=%s", admin_user.id, user_id, req.is_active)
    return {"updated": True, "user_id": user_id, "is_active": req.is_active}


@app.post("/api/admin/users/{user_id}/reset-password")
def admin_reset_user_password(
    user_id: int,
    req: AdminResetPasswordRequest,
    admin_user: UserRecord = Depends(require_admin),
) -> dict[str, Any]:
    weak_err = validate_password_strength(req.new_password)
    if weak_err:
        raise HTTPException(status_code=400, detail=weak_err)
    ok = db.admin_reset_password(user_id=user_id, new_password=req.new_password, must_change=req.must_change_password)
    if not ok:
        raise HTTPException(status_code=404, detail="Không tìm thấy tài khoản.")
    logger.info("Admin user_id=%s da dat lai mat khau cho target_user_id=%s", admin_user.id, user_id)
    return {"reset": True, "user_id": user_id}
