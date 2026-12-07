"""Cơ chế tự học & tăng tốc Semantic Cache có phân quyền RBAC + quy trình Admin duyệt.

Nguyên tắc an toàn doanh nghiệp (Pilot/Production):
1. Nhân viên bấm 👍 chỉ tạo ĐỀ XUẤT ở trạng thái `pending` — chưa phục vụ đồng nghiệp để tránh
   rủi ro bấm nhầm câu sai làm "đầu độc" tri thức chung.
2. Chỉ sau khi Quản trị viên (Admin) bấm Duyệt (`approved`) hoặc trực tiếp dạy (`admin_taught`),
   tri thức mới được đưa vào Semantic Cache dùng chung.
3. Mọi mục tri thức luôn gắn `allowed_roles` bằng GIAO quyền của các tài liệu nguồn và BẮT BUỘC
   lọc quyền TRƯỚC khi chấm tương đồng cosine.
4. Khi Admin nạp lại tài liệu (`reindex`), cache từ `thumbs_up` tự động vô hiệu hóa để tránh dữ liệu cũ.
"""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

import numpy as np

from app.ai_engine import ai_engine
from app.db import db

DEPARTMENT_ALLOWED_ROLES: dict[str, list[str]] = {
    "public": ["employee", "hr", "it", "finance", "admin"],
    "hr": ["hr", "admin"],
    "it": ["it", "admin"],
    "finance": ["finance", "admin"],
}

# Ngưỡng cosine rất chặt để chỉ hit khi câu hỏi thực sự đồng nghĩa
CACHE_SIM_THRESHOLD_THUMBS_UP = 0.935
CACHE_SIM_THRESHOLD_ADMIN = 0.915


@dataclass
class LearnedHit:
    qa_id: int
    question: str
    answer: str
    sources: list[dict[str, Any]]
    department: str
    response_type: str
    origin: str
    similarity: float
    elapsed_seconds: float


class SelfLearningService:
    """Quản lý bộ nhớ ngữ nghĩa đã được Admin duyệt và vòng lặp học từ phản hồi."""

    @staticmethod
    def _to_unit_bytes(vec: list[float]) -> tuple[bytes, int]:
        arr = np.asarray(vec, dtype=np.float32)
        norm = float(np.linalg.norm(arr))
        if norm > 0:
            arr = arr / norm
        return arr.tobytes(), int(arr.shape[0])

    def lookup(
        self,
        question: str,
        user_roles: list[str],
        mode: str = "auto",
    ) -> LearnedHit | None:
        """Chỉ tra cứu các mục tri thức ĐÃ ĐƯỢC ADMIN DUYỆT (`approved`) và đúng quyền RBAC."""
        role_set = {r.strip().lower() for r in user_roles if r.strip()}
        if not role_set:
            return None

        rows = db.get_active_verified_qa_rows(approval_status="approved")
        if not rows:
            return None

        t0 = time.perf_counter()
        q_vec = np.asarray(ai_engine.embed_query(question), dtype=np.float32)
        q_norm = float(np.linalg.norm(q_vec))
        if q_norm > 0:
            q_vec = q_vec / q_norm

        best_row: dict[str, Any] | None = None
        best_sim = -1.0

        for row in rows:
            if mode == "rag_only" and row["response_type"] == "general":
                continue

            entry_roles = {r.lower() for r in row["allowed_roles"]}
            if not (role_set & entry_roles):
                continue

            if int(row["dim"]) != int(q_vec.shape[0]):
                continue

            vec = np.frombuffer(row["vector_blob"], dtype=np.float32)
            sim = float(np.dot(vec, q_vec))
            threshold = (
                CACHE_SIM_THRESHOLD_ADMIN
                if row["origin"] == "admin_taught"
                else CACHE_SIM_THRESHOLD_THUMBS_UP
            )
            if sim >= threshold and sim > best_sim:
                best_sim = sim
                best_row = row

        if best_row is None:
            return None

        db.increment_verified_qa_hit(best_row["id"])
        elapsed = time.perf_counter() - t0
        return LearnedHit(
            qa_id=best_row["id"],
            question=best_row["question"],
            answer=best_row["answer"],
            sources=best_row["sources"],
            department=best_row["department"],
            response_type=best_row["response_type"],
            origin=best_row["origin"],
            similarity=round(best_sim, 4),
            elapsed_seconds=elapsed,
        )

    def learn_from_positive_feedback(
        self,
        message_id: int,
        user_id: int,
        username: str,
    ) -> int | None:
        """Đưa câu trả lời được bấm 👍 vào hàng chờ Admin duyệt (`approval_status='pending'`)."""
        pair = db.get_qa_pair_for_message(message_id=message_id, user_id=user_id)
        if pair is None:
            return None

        answer = pair["answer"].strip()
        question = pair["question"].strip()
        sources = pair["sources"]

        if not question or len(answer) < 20 or "Không tìm thấy thông tin đủ căn cứ" in answer:
            return None

        if sources:
            role_sets = [
                set(DEPARTMENT_ALLOWED_ROLES.get(str(s.get("department", "")).lower(), ["admin"]))
                for s in sources
            ]
            allowed_roles = sorted(set.intersection(*role_sets)) if role_sets else ["admin"]
            depts = [str(s.get("department", "public")).lower() for s in sources]
            department = next((d for d in depts if d != "public"), "public")
            response_type = "rag"
        else:
            allowed_roles = list(DEPARTMENT_ALLOWED_ROLES["public"])
            department = "public"
            response_type = "general"

        vec = ai_engine.embed_query(question)
        vec_bytes, dim = self._to_unit_bytes(vec)
        return db.save_verified_qa(
            question=question,
            answer=answer,
            sources=sources,
            department=department,
            allowed_roles=allowed_roles,
            response_type=response_type,
            origin="thumbs_up",
            vector_bytes=vec_bytes,
            dim=dim,
            created_by=username,
            source_message_id=message_id,
            approval_status="pending",
            approved_by=None,
        )

    def approve_proposal(self, qa_id: int, admin_username: str) -> bool:
        return db.approve_verified_qa(qa_id=qa_id, admin_username=admin_username)

    def reject_proposal(self, qa_id: int) -> bool:
        return db.reject_verified_qa(qa_id=qa_id)

    def teach_correction(
        self,
        question: str,
        corrected_answer: str,
        department: str,
        admin_username: str,
        resolve_message_id: int | None = None,
    ) -> int:
        """Admin dạy trực tiếp câu trả lời chuẩn (được duyệt ngay lập tức)."""
        dept = department.strip().lower()
        if dept not in DEPARTMENT_ALLOWED_ROLES:
            raise ValueError(f"Phòng ban không hợp lệ: {department}. Chọn trong {list(DEPARTMENT_ALLOWED_ROLES)}.")

        allowed_roles = list(DEPARTMENT_ALLOWED_ROLES[dept])
        vec = ai_engine.embed_query(question)
        vec_bytes, dim = self._to_unit_bytes(vec)

        synthetic_source = [
            {
                "doc_name": f"tri_thuc_admin_{dept}.verified",
                "doc_path": f"{dept}/admin_verified",
                "department": dept,
                "chunk_index": 0,
                "score": 1.0,
                "excerpt": corrected_answer[:350],
            }
        ]
        qa_id = db.save_verified_qa(
            question=question,
            answer=corrected_answer,
            sources=synthetic_source,
            department=dept,
            allowed_roles=allowed_roles,
            response_type="rag",
            origin="admin_taught",
            vector_bytes=vec_bytes,
            dim=dim,
            created_by=admin_username,
            approval_status="approved",
            approved_by=admin_username,
        )
        if resolve_message_id is not None:
            db.mark_feedback_resolved(resolve_message_id)
        return qa_id

    @staticmethod
    def _serialize_qa(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": r["id"],
            "question": r["question"],
            "answer": r["answer"],
            "department": r["department"],
            "allowed_roles": r["allowed_roles"],
            "origin": r["origin"],
            "hit_count": r["hit_count"],
            "created_by": r["created_by"],
            "approved_by": r.get("approved_by"),
            "approval_status": r.get("approval_status", "approved"),
            "created_at": r["created_at"],
        }

    def get_dashboard(self) -> dict[str, Any]:
        approved_rows = db.get_active_verified_qa_rows(approval_status="approved")
        pending_rows = db.get_active_verified_qa_rows(approval_status="pending")
        neg_items = db.list_negative_feedback(include_resolved=False)
        total_hits = sum(r["hit_count"] for r in approved_rows)
        return {
            "stats": {
                "total_learned": len(approved_rows),
                "pending_approvals": len(pending_rows),
                "total_cache_hits": total_hits,
                "pending_negative_feedback": len(neg_items),
            },
            "pending_approvals": [self._serialize_qa(r) for r in pending_rows],
            "learned_qa": [self._serialize_qa(r) for r in approved_rows],
            "negative_feedback": neg_items,
        }


learning_service = SelfLearningService()
