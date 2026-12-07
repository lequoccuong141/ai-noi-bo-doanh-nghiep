"""Lớp kho vector trừu tượng hỗ trợ cả hai chế độ (không cần grpcio/cygrpc):

1. Local Embedded (SQLite + NumPy, mặc định khi phát triển trên Windows):
   - Lưu vector float32 và metadata phân quyền trong SQLite (`data/qdrant/vector_store.db`).
   - Lọc phân quyền `allowed_roles` TRƯỚC khi tính điểm tương đồng cosine bằng NumPy.
   - Không phụ thuộc DLL gRPC bên thứ ba nên chạy mượt dưới Windows Application Control.
2. Qdrant Server qua REST HTTP (khi cấu hình `QDRANT_URL`, ví dụ `http://qdrant:6333` trong Docker):
   - Giao tiếp trực tiếp REST API của Qdrant bằng `httpx` (thuần Python).
   - Đẩy bộ lọc phân quyền `allowed_roles` xuống thẳng máy chủ Qdrant.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import numpy as np

# Từ dừng tiếng Việt thông dụng (không tính điểm BM25 để tránh nhiễu)
_VI_STOPWORDS = {
    "là", "và", "của", "cho", "có", "các", "những", "một", "được", "trong",
    "khi", "thì", "với", "từ", "đến", "về", "hay", "hoặc", "như", "thế",
    "nào", "bao", "nhiêu", "tôi", "bạn", "mình", "cần", "phải", "nên",
    "để", "này", "đó", "đây", "vào", "ra", "lên", "xuống", "làm", "gì",
    "tại", "bởi", "theo", "sau", "trước", "trên", "dưới", "cũng", "đã",
    "đang", "sẽ", "không", "chưa", "rất", "hơn", "nhất", "mỗi", "mọi",
}

_TOKEN_RE = re.compile(r"[0-9a-zA-ZÀ-ỹ]+", re.UNICODE)


def _tokenize_bm25(text: str) -> list[str]:
    tokens = [t.lower() for t in _TOKEN_RE.findall(text)]
    return [t for t in tokens if len(t) >= 2 and t not in _VI_STOPWORDS]


def _bm25_scores(query_tokens: list[str], docs_tokens: list[list[str]], k1: float = 1.5, b: float = 0.75) -> np.ndarray:
    """Tính điểm BM25 thuần Python cho tập đoạn văn bản đã lọc quyền RBAC."""
    n_docs = len(docs_tokens)
    if n_docs == 0 or not query_tokens:
        return np.zeros(n_docs, dtype=np.float32)

    doc_lens = [len(d) for d in docs_tokens]
    avgdl = sum(doc_lens) / max(n_docs, 1)

    q_unique = list(dict.fromkeys(query_tokens))
    df: dict[str, int] = {t: 0 for t in q_unique}
    tf_list: list[Counter[str]] = []
    for dt in docs_tokens:
        c = Counter(dt)
        tf_list.append(c)
        for t in q_unique:
            if c[t] > 0:
                df[t] += 1

    scores = np.zeros(n_docs, dtype=np.float32)
    for i, c in enumerate(tf_list):
        dl = doc_lens[i]
        denom_norm = k1 * (1.0 - b + b * dl / max(avgdl, 1.0))
        s = 0.0
        for t in q_unique:
            tf = c[t]
            if tf == 0:
                continue
            idf = math.log(1.0 + (n_docs - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * (tf * (k1 + 1.0)) / (tf + denom_norm)
        scores[i] = s
    return scores


@dataclass
class VectorRecord:
    id: str
    vector: list[float]
    payload: dict[str, Any]


@dataclass
class ScoredRecord:
    id: str
    score: float
    payload: dict[str, Any]


class LocalSQLiteVectorStore:
    """Kho vector nhúng bằng SQLite + NumPy với lọc phân quyền ngay ở bước truy vấn."""

    def __init__(self, storage_dir: Path, collection_name: str) -> None:
        self.storage_dir = storage_dir
        self.collection_name = collection_name
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.storage_dir / f"{collection_name}.sqlite3"
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY,
                    doc_name TEXT NOT NULL,
                    doc_path TEXT NOT NULL,
                    department TEXT NOT NULL,
                    allowed_roles TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    vector BLOB NOT NULL,
                    dim INTEGER NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_dept ON chunks(department)")
            conn.commit()

    def recreate(self, vector_dim: int) -> None:
        del vector_dim
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM chunks")
            conn.commit()

    def upsert(self, records: list[VectorRecord]) -> None:
        if not records:
            return
        rows = []
        for rec in records:
            vec = np.asarray(rec.vector, dtype=np.float32)
            norm = float(np.linalg.norm(vec))
            if norm > 0:
                vec = vec / norm
            p = rec.payload
            rows.append(
                (
                    rec.id,
                    str(p.get("doc_name", "")),
                    str(p.get("doc_path", "")),
                    str(p.get("department", "public")),
                    json.dumps(list(p.get("allowed_roles", [])), ensure_ascii=False),
                    int(p.get("chunk_index", 0)),
                    str(p.get("text", "")),
                    vec.tobytes(),
                    int(vec.shape[0]),
                )
            )

        with self._lock, self._connect() as conn:
            conn.executemany(
                """
                INSERT OR REPLACE INTO chunks
                (id, doc_name, doc_path, department, allowed_roles, chunk_index, text, vector, dim)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.commit()

    def count(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM chunks").fetchone()
            return int(row["cnt"]) if row else 0

    def search(
        self,
        query_vector: list[float],
        allowed_roles: list[str],
        limit: int = 4,
        query_text: str = "",
    ) -> list[ScoredRecord]:
        """Lọc quyền theo allowed_roles trước, rồi tìm kiếm lai (Vector Cosine + BM25 RRF)."""
        if not allowed_roles:
            return []
        role_set = {r.strip().lower() for r in allowed_roles if r.strip()}
        if not role_set:
            return []

        q = np.asarray(query_vector, dtype=np.float32)
        q_norm = float(np.linalg.norm(q))
        if q_norm > 0:
            q = q / q_norm

        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, doc_name, doc_path, department, allowed_roles, chunk_index, text, vector, dim FROM chunks"
            ).fetchall()

        authorized_rows: list[tuple[sqlite3.Row, list[str]]] = []
        vectors: list[np.ndarray] = []

        # Áp dụng RBAC ngay tại bước lọc truy xuất trước khi chấm điểm
        for row in rows:
            doc_roles = [r.lower() for r in json.loads(row["allowed_roles"])]
            if not (role_set & set(doc_roles)):
                continue
            vec = np.frombuffer(row["vector"], dtype=np.float32)
            if vec.shape[0] != q.shape[0]:
                continue
            authorized_rows.append((row, doc_roles))
            vectors.append(vec)

        if not vectors:
            return []

        matrix = np.vstack(vectors)
        vec_scores = matrix @ q  # Vector đã chuẩn hóa L2 nên tích vô hướng = cosine similarity

        # Hybrid Search: kết hợp BM25 từ khóa/mã số + Reciprocal Rank Fusion (RRF)
        n = len(authorized_rows)
        if query_text.strip():
            q_tokens = _tokenize_bm25(query_text)
            docs_tokens = [
                _tokenize_bm25(f"{row['doc_name']} {row['text']}")
                for row, _ in authorized_rows
            ]
            lex_scores = _bm25_scores(q_tokens, docs_tokens)
            max_lex = float(lex_scores.max()) if n > 0 else 0.0
        else:
            lex_scores = np.zeros(n, dtype=np.float32)
            max_lex = 0.0

        # Tính thứ hạng RRF (k=60) khi có khớp từ khóa BM25
        vec_order = np.argsort(vec_scores)[::-1]
        if max_lex > 0.0:
            vec_rank = np.empty(n, dtype=np.int32)
            vec_rank[vec_order] = np.arange(1, n + 1)

            lex_order = np.argsort(lex_scores)[::-1]
            lex_rank = np.empty(n, dtype=np.int32)
            lex_rank[lex_order] = np.arange(1, n + 1)

            rrf = (1.0 / (60.0 + vec_rank)) + np.where(lex_scores > 0.0, 0.7 / (60.0 + lex_rank), 0.0)
            top_indices = np.argsort(rrf)[::-1][:limit]
        else:
            top_indices = vec_order[:limit]

        results: list[ScoredRecord] = []
        for idx in top_indices:
            i = int(idx)
            row, doc_roles = authorized_rows[i]
            # Cộng điểm thưởng nhẹ (tối đa +0.035) khi khớp từ khóa BM25 mạnh (ví dụ mã L5-L6, cổng 51820)
            # Chỉ thưởng khi cosine đã có độ liên quan tối thiểu (>= 0.80) để không gây nhận nhầm
            base_cos = float(vec_scores[i])
            bm25_val = float(lex_scores[i])
            lex_boost = min(0.035, 0.012 * bm25_val) if (bm25_val > 1.2 and base_cos >= 0.80) else 0.0
            final_score = min(1.0, base_cos + lex_boost)

            results.append(
                ScoredRecord(
                    id=str(row["id"]),
                    score=final_score,
                    payload={
                        "doc_name": row["doc_name"],
                        "doc_path": row["doc_path"],
                        "department": row["department"],
                        "allowed_roles": doc_roles,
                        "chunk_index": int(row["chunk_index"]),
                        "text": row["text"],
                        "cosine_score": round(base_cos, 4),
                        "bm25_score": round(bm25_val, 3),
                    },
                )
            )
        results.sort(key=lambda r: r.score, reverse=True)
        return results

    def close(self) -> None:
        return None


class QdrantHTTPVectorStore:
    """Kho vector kết nối Qdrant Server qua REST API thuần HTTP (không cần grpcio)."""

    def __init__(self, base_url: str, collection_name: str, timeout: float = 30.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.collection_name = collection_name
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout)

    def recreate(self, vector_dim: int) -> None:
        self._client.delete(f"/collections/{self.collection_name}")
        resp = self._client.put(
            f"/collections/{self.collection_name}",
            json={"vectors": {"size": vector_dim, "distance": "Cosine"}},
        )
        resp.raise_for_status()

    def upsert(self, records: list[VectorRecord]) -> None:
        if not records:
            return
        points = [{"id": r.id, "vector": r.vector, "payload": r.payload} for r in records]
        resp = self._client.put(
            f"/collections/{self.collection_name}/points?wait=true",
            json={"points": points},
        )
        resp.raise_for_status()

    def count(self) -> int:
        resp = self._client.get(f"/collections/{self.collection_name}")
        if resp.status_code == 404:
            return 0
        resp.raise_for_status()
        return int(resp.json().get("result", {}).get("points_count", 0))

    def search(
        self,
        query_vector: list[float],
        allowed_roles: list[str],
        limit: int = 4,
        query_text: str = "",
    ) -> list[ScoredRecord]:
        del query_text
        if not allowed_roles:
            return []

        body = {
            "query": query_vector,
            "limit": limit,
            "with_payload": True,
            "filter": {
                "must": [
                    {
                        "key": "allowed_roles",
                        "match": {"any": [r.lower() for r in allowed_roles]},
                    }
                ]
            },
        }
        resp = self._client.post(f"/collections/{self.collection_name}/points/query", json=body)
        if resp.status_code == 404:
            return []
        resp.raise_for_status()
        points = resp.json().get("result", {}).get("points", [])
        return [
            ScoredRecord(
                id=str(pt.get("id", "")),
                score=float(pt.get("score", 0.0)),
                payload=dict(pt.get("payload") or {}),
            )
            for pt in points
        ]

    def close(self) -> None:
        self._client.close()


def create_vector_store(qdrant_url: str, qdrant_path: Path, collection_name: str):
    if qdrant_url:
        return QdrantHTTPVectorStore(base_url=qdrant_url, collection_name=collection_name)
    return LocalSQLiteVectorStore(storage_dir=qdrant_path, collection_name=collection_name)
