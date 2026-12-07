#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "===================================================================="
echo "  TRO LY AI NOI BO DOANH NGHIEP (1-Click Local Desktop / Web App)"
echo "  100% Local Python AI + RAG + RBAC - Khong gui du lieu ra ngoai"
echo "===================================================================="
echo ""

# 1. Kiểm tra Python 3.10+
if ! command -v python3 >/dev/null 2>&1; then
  echo "[LOI] Khong tim thay python3. Vui long cai dat Python 3.10+ truoc."
  exit 1
fi

python3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" || {
  echo "[LOI] Can Python 3.10 tro len (hien tai: $(python3 --version))."
  exit 1
}

# 2. Tạo môi trường ảo .venv nếu chưa có
if [ ! -x ".venv/bin/python" ]; then
  echo "[1/3] Dang tao moi truong ao Python (.venv)..."
  python3 -m venv .venv
fi

VENV_PY=".venv/bin/python"

# 3. Cài thư viện lần đầu
if ! "$VENV_PY" -c "import importlib.util, sys; mods=['fastapi','uvicorn','torch','transformers','pypdf']; sys.exit(0 if all(importlib.util.find_spec(m) for m in mods) else 1)" >/dev/null 2>&1; then
  echo "[2/3] Lan chay dau tien: dang cai dat thu vien can thiet..."
  "$VENV_PY" -m pip install --upgrade pip

  if [ "$(uname -s)" = "Linux" ]; then
    if command -v nvidia-smi >/dev/null 2>&1; then
      echo "[GPU] Phat hien GPU NVIDIA - dang cai PyTorch CUDA..."
      "$VENV_PY" -m pip install torch --index-url https://download.pytorch.org/whl/cu126 || "$VENV_PY" -m pip install torch
    else
      echo "[CPU] Dang cai PyTorch ban CPU gon nhe..."
      "$VENV_PY" -m pip install torch --index-url https://download.pytorch.org/whl/cpu || "$VENV_PY" -m pip install torch
    fi
  else
    echo "[macOS] Dang cai PyTorch (ho tro Apple Silicon MPS / CPU)..."
    "$VENV_PY" -m pip install torch
  fi

  "$VENV_PY" -m pip install -r requirements.txt
else
  echo "[OK] Moi truong Python da san sang."
fi

echo ""
echo "[3/3] Dang khoi chay Tro Ly AI Noi Bo..."
echo "(Lan hoi AI dau tien se tu dong tai model vao ./models, sau do chay 100% offline)"
echo ""

exec "$VENV_PY" launcher.py "$@"
