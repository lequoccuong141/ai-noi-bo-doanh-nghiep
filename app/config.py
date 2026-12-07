"""Cấu hình trung tâm cho backend Trợ lý AI nội bộ."""

from pathlib import Path
import os
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env_bool(key: str, default: bool = False) -> bool:
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    BASE_DIR: Path = BASE_DIR
    MODELS_DIR: Path = (BASE_DIR / os.getenv("MODELS_DIR", "./models")).resolve()
    OFFLINE_MODE: bool = _env_bool("OFFLINE_MODE", False)

    # Embedded LLM (PyTorch + Hugging Face Transformers)
    LLM_MODEL_ID: str = os.getenv("LLM_MODEL_ID", "Qwen/Qwen2.5-1.5B-Instruct")
    LLM_DEVICE: str = os.getenv("LLM_DEVICE", "auto")
    LLM_MAX_NEW_TOKENS: int = int(os.getenv("LLM_MAX_NEW_TOKENS", "512"))
    LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0.1"))

    # Embedded Embedding (PyTorch + Hugging Face Transformers)
    EMBED_MODEL_ID: str = os.getenv("EMBED_MODEL_ID", "intfloat/multilingual-e5-small")
    EMBED_DEVICE: str = os.getenv("EMBED_DEVICE", "cpu")

    # Vector DB (Qdrant) & RAG
    DOCS_DIR: Path = (BASE_DIR / os.getenv("DOCS_DIR", "./data/docs")).resolve()
    QDRANT_URL: str = os.getenv("QDRANT_URL", "").strip()
    QDRANT_PATH: Path = (BASE_DIR / os.getenv("QDRANT_PATH", "./data/qdrant")).resolve()
    QDRANT_COLLECTION: str = os.getenv("QDRANT_COLLECTION", "company_docs")
    RAG_TOP_K: int = int(os.getenv("RAG_TOP_K", "3"))
    RAG_SCORE_THRESHOLD: float = float(os.getenv("RAG_SCORE_THRESHOLD", "0.855"))
    RAG_CHUNK_SIZE: int = int(os.getenv("RAG_CHUNK_SIZE", "700"))
    RAG_CHUNK_OVERLAP: int = int(os.getenv("RAG_CHUNK_OVERLAP", "120"))

    # App DB & Auth
    DATABASE_URL: str = os.getenv("DATABASE_URL", f"sqlite:///{(BASE_DIR / 'data' / 'app.db').as_posix()}")
    JWT_SECRET_KEY: str = os.getenv("JWT_SECRET_KEY", "dev-only-change-before-production")
    JWT_EXPIRE_MINUTES: int = int(os.getenv("JWT_EXPIRE_MINUTES", "480"))

    # Pilot / Production security hardening
    DEMO_MODE: bool = _env_bool("DEMO_MODE", False)
    INIT_ADMIN_PASSWORD: str = os.getenv("INIT_ADMIN_PASSWORD", "").strip()
    LOGIN_MAX_ATTEMPTS: int = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
    LOGIN_LOCKOUT_SECONDS: int = int(os.getenv("LOGIN_LOCKOUT_SECONDS", "900"))
    MAX_UPLOAD_MB: int = int(os.getenv("MAX_UPLOAD_MB", "25"))

    # Concurrency guard
    MAX_CONCURRENT_LLM_REQUESTS: int = int(os.getenv("MAX_CONCURRENT_LLM_REQUESTS", "1"))
    MAX_QUEUE_SIZE: int = int(os.getenv("MAX_QUEUE_SIZE", "20"))


settings = Settings()
