# Dockerfile triển khai Trợ lý AI Nội bộ (hỗ trợ cả CPU lẫn NVIDIA GPU trên máy chủ Linux)
FROM python:3.12-slim

ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HUB_DISABLE_SYMLINKS_WARNING=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Cài thư viện hệ thống tối thiểu và tạo người dùng không có quyền root
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/bash appuser

# Cài PyTorch theo kiến trúc máy chủ (CPU hoặc CUDA cu126 qua build-arg)
RUN pip install --index-url ${TORCH_INDEX_URL} torch

# Cài các gói ứng dụng thuần Python (không dùng grpcio hay DLL không cần thiết)
RUN pip install \
    fastapi \
    uvicorn \
    python-multipart \
    python-dotenv \
    httpx \
    numpy \
    transformers \
    huggingface-hub \
    accelerate \
    pypdf \
    python-docx

COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser scripts ./scripts

RUN mkdir -p /app/models /app/data/docs /app/data/qdrant \
    && chown -R appuser:appuser /app/models /app/data

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=40s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
