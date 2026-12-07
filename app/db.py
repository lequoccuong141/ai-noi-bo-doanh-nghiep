"""Cơ sở dữ liệu SQLite cho tài khoản, phân quyền, lịch sử hội thoại và phản hồi."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import secrets
import sqlite3
import threading
from typing import Any

from app.auth import hash_password, verify_password
from app.config import settings

logger = logging.getLogger("ai_assistant.db")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_sqlite_path(database_url: str) -> Path:
    prefix = "sqlite:///"
    if database_url.startswith(prefix):
        raw = database_url[len(prefix) :]
        p = Path(raw)
        if not p.is_absolute():
            p = (settings.BASE_DIR / p).resolve()
        return p
    return (settings.BASE_DIR / "data" / "app.db").resolve()


@dataclass
class UserRecord:
    id: int
    username: str
    full_name: str
    department: str
    roles: list[str]
    is_active: bool
    must_change_password: bool = False


DEMO_USERS = [
    ("nhanvien", "Nguyễn Văn An", "business", ["employee"], "NhanVien@123"),
    ("hr", "Trần Thị Minh (HR)", "hr", ["employee", "hr"], "Hr@123456"),
    ("it", "Lê Hoàng Nam (IT)", "it", ["employee", "it"], "It@123456"),
    ("finance", "Phạm Thu Hà (Tài chính)", "finance", ["employee", "finance"], "Finance@123"),
    ("admin", "Quản trị Hệ thống", "admin", ["employee", "hr", "it", "finance", "admin"], "Admin@123"),
]


class Database:
    """Quản lý SQLite thread-safe cho toàn backend."""

    def __init__(self, database_url: str | None = None) -> None:
        self.db_path = _resolve_sqlite_path(database_url or settings.DATABASE_URL)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.init_schema()
        self.seed_initial_users_if_empty()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    full_name TEXT NOT NULL,
                    department TEXT NOT NULL,
                    roles_json TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    must_change_password INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_conv_user ON conversations(user_id, updated_at DESC);

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    found INTEGER NOT NULL DEFAULT 1,
                    elapsed_seconds REAL NOT NULL DEFAULT 0.0,
                    feedback INTEGER,
                    feedback_note TEXT,
                    feedback_resolved INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id, id ASC);

                CREATE TABLE IF NOT EXISTS verified_qa (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    question TEXT NOT NULL,
                    answer TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    department TEXT NOT NULL DEFAULT 'public',
                    allowed_roles_json TEXT NOT NULL,
                    response_type TEXT NOT NULL DEFAULT 'rag',
                    origin TEXT NOT NULL DEFAULT 'thumbs_up',
                    source_message_id INTEGER,
                    vector_blob BLOB NOT NULL,
                    dim INTEGER NOT NULL,
                    hit_count INTEGER NOT NULL DEFAULT 0,
                    created_by TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    approval_status TEXT NOT NULL DEFAULT 'approved',
                    approved_by TEXT,
                    is_active INTEGER NOT NULL DEFAULT 1
                );
                CREATE INDEX IF NOT EXISTS idx_vqa_active ON verified_qa(is_active, approval_status, origin);
                """
            )
            # Đảm bảo tương thích ngược với file app.db đã tạo trước đó
            user_cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "must_change_password" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0")

            msg_cols = {r["name"] for r in conn.execute("PRAGMA table_info(messages)").fetchall()}
            if "feedback_resolved" not in msg_cols:
                conn.execute("ALTER TABLE messages ADD COLUMN feedback_resolved INTEGER NOT NULL DEFAULT 0")

            vqa_cols = {r["name"] for r in conn.execute("PRAGMA table_info(verified_qa)").fetchall()}
            if "approval_status" not in vqa_cols:
                conn.execute("ALTER TABLE verified_qa ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'approved'")
            if "approved_by" not in vqa_cols:
                conn.execute("ALTER TABLE verified_qa ADD COLUMN approved_by TEXT")
            conn.commit()

    def seed_initial_users_if_empty(self) -> None:
        with self._lock, self._connect() as conn:
            cnt = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
            if cnt > 0:
                return
            now = _utc_now()
            if settings.DEMO_MODE:
                for username, full_name, dept, roles, raw_pw in DEMO_USERS:
                    conn.execute(
                        """
                        INSERT INTO users (
                            username, full_name, department, roles_json, password_hash,
                            is_active, must_change_password, created_at
                        )
                        VALUES (?, ?, ?, ?, ?, 1, 0, ?)
                        """,
                        (username, full_name, dept, json.dumps(roles), hash_password(raw_pw), now),
                    )
            else:
                init_pw = settings.INIT_ADMIN_PASSWORD or f"Admin@{secrets.token_urlsafe(10)}9"
                conn.execute(
                    """
                    INSERT INTO users (
                        username, full_name, department, roles_json, password_hash,
                        is_active, must_change_password, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, 1, 1, ?)
                    """,
                    (
                        "admin",
                        "Quản trị Hệ thống",
                        "admin",
                        json.dumps(["employee", "hr", "it", "finance", "admin"]),
                        hash_password(init_pw),
                        now,
                    ),
                )
                if not settings.INIT_ADMIN_PASSWORD:
                    logger.warning(
                        "Khoi tao tai khoan 'admin' lan dau (hay doi mat khau ngay sau khi dang nhap): %s",
                        init_pw,
                    )
            conn.commit()

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> UserRecord:
        keys = row.keys()
        return UserRecord(
            id=int(row["id"]),
            username=str(row["username"]),
            full_name=str(row["full_name"]),
            department=str(row["department"]),
            roles=list(json.loads(row["roles_json"])),
            is_active=bool(row["is_active"]),
            must_change_password=bool(row["must_change_password"]) if "must_change_password" in keys else False,
        )

    # ------------------------------------------------------------------
    # Users & Auth
    # ------------------------------------------------------------------
    def authenticate_user(self, username: str, password: str) -> UserRecord | None:
        clean_user = username.strip().lower()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE LOWER(username) = ?", (clean_user,)).fetchone()
        if row is None or not bool(row["is_active"]):
            return None
        if not verify_password(password, str(row["password_hash"])):
            return None
        return self._row_to_user(row)

    def get_user_by_id(self, user_id: int) -> UserRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None or not bool(row["is_active"]):
            return None
        return self._row_to_user(row)

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, username, full_name, department, roles_json,
                       is_active, must_change_password, created_at
                FROM users ORDER BY id ASC
                """
            ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "username": r["username"],
                "full_name": r["full_name"],
                "department": r["department"],
                "roles": json.loads(r["roles_json"]),
                "is_active": bool(r["is_active"]),
                "must_change_password": bool(r["must_change_password"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def create_user(
        self,
        username: str,
        full_name: str,
        department: str,
        roles: list[str],
        password: str,
        must_change_password: bool = True,
    ) -> UserRecord:
        clean_user = username.strip().lower()
        clean_roles = sorted({r.strip().lower() for r in roles if r.strip()}) or ["employee"]
        now = _utc_now()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO users (
                    username, full_name, department, roles_json, password_hash,
                    is_active, must_change_password, created_at
                )
                VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (
                    clean_user,
                    full_name.strip(),
                    department.strip().lower(),
                    json.dumps(clean_roles),
                    hash_password(password),
                    1 if must_change_password else 0,
                    now,
                ),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
        assert row is not None
        return self._row_to_user(row)

    def change_password(self, user_id: int, old_password: str, new_password: str) -> bool:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT password_hash, is_active FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None or not bool(row["is_active"]):
                return False
            if not verify_password(old_password, str(row["password_hash"])):
                return False
            conn.execute(
                "UPDATE users SET password_hash = ?, must_change_password = 0 WHERE id = ?",
                (hash_password(new_password), user_id),
            )
            conn.commit()
            return True

    def admin_reset_password(self, user_id: int, new_password: str, must_change: bool = True) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE users SET password_hash = ?, must_change_password = ? WHERE id = ?",
                (hash_password(new_password), 1 if must_change else 0, user_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def set_user_active(self, user_id: int, is_active: bool) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE users SET is_active = ? WHERE id = ?",
                (1 if is_active else 0, user_id),
            )
            conn.commit()
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Conversations & Messages (tách biệt tuyệt đối theo user_id)
    # ------------------------------------------------------------------
    def create_conversation(self, user_id: int, title: str = "Cuộc trò chuyện mới") -> dict[str, Any]:
        now = _utc_now()
        clean_title = (title.strip() or "Cuộc trò chuyện mới")[:80]
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO conversations (user_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (user_id, clean_title, now, now),
            )
            conn.commit()
            conv_id = int(cur.lastrowid)
        return {"id": conv_id, "title": clean_title, "created_at": now, "updated_at": now}

    def list_conversations(self, user_id: int, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, title, created_at, updated_at
                FROM conversations
                WHERE user_id = ?
                ORDER BY updated_at DESC, id DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_conversation_for_user(self, conversation_id: int, user_id: int) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT id, user_id, title, created_at, updated_at FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            ).fetchone()
        return dict(row) if row else None

    def delete_conversation_for_user(self, conversation_id: int, user_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM conversations WHERE id = ? AND user_id = ?",
                (conversation_id, user_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def add_message(
        self,
        conversation_id: int,
        user_id: int,
        role: str,
        content: str,
        sources: list[dict[str, Any]] | None = None,
        found: bool = True,
        elapsed_seconds: float = 0.0,
    ) -> int:
        now = _utc_now()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages (
                    conversation_id, user_id, role, content, sources_json, found, elapsed_seconds, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conversation_id,
                    user_id,
                    role,
                    content,
                    json.dumps(sources or [], ensure_ascii=False),
                    1 if found else 0,
                    float(elapsed_seconds),
                    now,
                ),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ? AND user_id = ?",
                (now, conversation_id, user_id),
            )
            conn.commit()
            return int(cur.lastrowid)

    def get_messages(self, conversation_id: int, user_id: int) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, conversation_id, role, content, sources_json, found, elapsed_seconds,
                       feedback, feedback_note, created_at
                FROM messages
                WHERE conversation_id = ? AND user_id = ?
                ORDER BY id ASC
                """,
                (conversation_id, user_id),
            ).fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            result.append(
                {
                    "id": int(r["id"]),
                    "conversation_id": int(r["conversation_id"]),
                    "role": r["role"],
                    "content": r["content"],
                    "sources": json.loads(r["sources_json"]),
                    "found": bool(r["found"]),
                    "elapsed_seconds": float(r["elapsed_seconds"]),
                    "feedback": r["feedback"],
                    "feedback_note": r["feedback_note"],
                    "created_at": r["created_at"],
                }
            )
        return result

    def set_message_feedback(
        self,
        message_id: int,
        user_id: int,
        feedback: int,
        note: str | None = None,
    ) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE messages
                SET feedback = ?, feedback_note = ?, feedback_resolved = 0
                WHERE id = ? AND user_id = ? AND role = 'assistant'
                """,
                (feedback, (note or "").strip()[:500] or None, message_id, user_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def get_qa_pair_for_message(self, message_id: int, user_id: int) -> dict[str, Any] | None:
        """Lấy câu trả lời của assistant cùng câu hỏi liền trước của nhân viên trong cùng hội thoại."""
        with self._lock, self._connect() as conn:
            ans = conn.execute(
                """
                SELECT id, conversation_id, user_id, content, sources_json, found
                FROM messages
                WHERE id = ? AND user_id = ? AND role = 'assistant'
                """,
                (message_id, user_id),
            ).fetchone()
            if ans is None:
                return None
            q_row = conn.execute(
                """
                SELECT content FROM messages
                WHERE conversation_id = ? AND user_id = ? AND role = 'user' AND id < ?
                ORDER BY id DESC LIMIT 1
                """,
                (ans["conversation_id"], user_id, ans["id"]),
            ).fetchone()
            if q_row is None:
                return None
        return {
            "message_id": int(ans["id"]),
            "question": str(q_row["content"]),
            "answer": str(ans["content"]),
            "sources": json.loads(ans["sources_json"]),
            "found": bool(ans["found"]),
        }

    def list_negative_feedback(self, include_resolved: bool = False) -> list[dict[str, Any]]:
        """Liệt kê các câu trả lời bị nhân viên đánh giá 👎 để Admin xem xét & dạy lại AI."""
        where_extra = "" if include_resolved else "AND m.feedback_resolved = 0"
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT m.id, m.conversation_id, m.content AS answer, m.sources_json,
                       m.feedback_note, m.feedback_resolved, m.created_at,
                       u.username, u.department,
                       (
                         SELECT q.content FROM messages q
                         WHERE q.conversation_id = m.conversation_id
                           AND q.role = 'user' AND q.id < m.id
                         ORDER BY q.id DESC LIMIT 1
                       ) AS question
                FROM messages m
                JOIN users u ON u.id = m.user_id
                WHERE m.role = 'assistant' AND m.feedback = -1 {where_extra}
                ORDER BY m.id DESC
                LIMIT 50
                """
            ).fetchall()
        return [
            {
                "message_id": int(r["id"]),
                "username": r["username"],
                "department": r["department"],
                "question": r["question"] or "",
                "answer": r["answer"],
                "sources": json.loads(r["sources_json"]),
                "feedback_note": r["feedback_note"],
                "resolved": bool(r["feedback_resolved"]),
                "created_at": r["created_at"],
            }
            for r in rows
            if r["question"]
        ]

    def mark_feedback_resolved(self, message_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE messages SET feedback_resolved = 1 WHERE id = ?", (message_id,))
            conn.commit()

    # ------------------------------------------------------------------
    # Verified Q&A / Semantic Cache (Tự học có phân quyền RBAC)
    # ------------------------------------------------------------------
    def save_verified_qa(
        self,
        question: str,
        answer: str,
        sources: list[dict[str, Any]],
        department: str,
        allowed_roles: list[str],
        response_type: str,
        origin: str,
        vector_bytes: bytes,
        dim: int,
        created_by: str,
        source_message_id: int | None = None,
        approval_status: str = "pending",
        approved_by: str | None = None,
    ) -> int:
        now = _utc_now()
        clean_roles = sorted({r.strip().lower() for r in allowed_roles if r.strip()})
        with self._lock, self._connect() as conn:
            # Tránh lưu trùng nhiều lần cùng một source_message_id
            if source_message_id is not None:
                existing = conn.execute(
                    "SELECT id FROM verified_qa WHERE source_message_id = ? AND is_active = 1",
                    (source_message_id,),
                ).fetchone()
                if existing is not None:
                    return int(existing["id"])

            cur = conn.execute(
                """
                INSERT INTO verified_qa (
                    question, answer, sources_json, department, allowed_roles_json,
                    response_type, origin, source_message_id, vector_blob, dim,
                    hit_count, created_by, created_at, approval_status, approved_by, is_active
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, 1)
                """,
                (
                    question.strip(),
                    answer.strip(),
                    json.dumps(sources, ensure_ascii=False),
                    department.strip().lower(),
                    json.dumps(clean_roles),
                    response_type,
                    origin,
                    source_message_id,
                    vector_bytes,
                    dim,
                    created_by,
                    now,
                    approval_status,
                    approved_by,
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    @staticmethod
    def _row_to_vqa(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": int(r["id"]),
            "question": r["question"],
            "answer": r["answer"],
            "sources": json.loads(r["sources_json"]),
            "department": r["department"],
            "allowed_roles": json.loads(r["allowed_roles_json"]),
            "response_type": r["response_type"],
            "origin": r["origin"],
            "vector_blob": r["vector_blob"],
            "dim": int(r["dim"]),
            "hit_count": int(r["hit_count"]),
            "created_by": r["created_by"],
            "created_at": r["created_at"],
            "approval_status": r["approval_status"],
            "approved_by": r["approved_by"],
        }

    def get_active_verified_qa_rows(self, approval_status: str = "approved") -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, question, answer, sources_json, department, allowed_roles_json,
                       response_type, origin, vector_blob, dim, hit_count, created_by,
                       created_at, approval_status, approved_by
                FROM verified_qa
                WHERE is_active = 1 AND approval_status = ?
                ORDER BY CASE WHEN origin = 'admin_taught' THEN 0 ELSE 1 END, id DESC
                """,
                (approval_status,),
            ).fetchall()
        return [self._row_to_vqa(r) for r in rows]

    def approve_verified_qa(self, qa_id: int, admin_username: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE verified_qa
                SET approval_status = 'approved', approved_by = ?
                WHERE id = ? AND is_active = 1 AND approval_status = 'pending'
                """,
                (admin_username, qa_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def reject_verified_qa(self, qa_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE verified_qa
                SET approval_status = 'rejected', is_active = 0
                WHERE id = ? AND is_active = 1 AND approval_status = 'pending'
                """,
                (qa_id,),
            )
            conn.commit()
            return cur.rowcount > 0

    def increment_verified_qa_hit(self, qa_id: int) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("UPDATE verified_qa SET hit_count = hit_count + 1 WHERE id = ?", (qa_id,))
            conn.commit()

    def deactivate_verified_qa(self, qa_id: int) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("UPDATE verified_qa SET is_active = 0 WHERE id = ?", (qa_id,))
            conn.commit()
            return cur.rowcount > 0

    def invalidate_thumbs_up_rag_cache(self) -> int:
        """Xóa cache tự học từ nút 👍 khi tài liệu gốc được nạp lại để tránh dữ liệu cũ."""
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE verified_qa SET is_active = 0 WHERE origin = 'thumbs_up' AND response_type = 'rag' AND is_active = 1"
            )
            conn.commit()
            return cur.rowcount


db = Database()
