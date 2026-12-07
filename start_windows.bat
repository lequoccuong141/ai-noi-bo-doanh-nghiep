@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"

title Tro Ly AI Noi Bo Doanh Nghiep - Local Desktop Launcher

echo ====================================================================
echo   TRO LY AI NOI BO DOANH NGHIEP (1-Click Local Desktop / Web App)
echo   100%% Local Python AI + RAG + RBAC - Khong gui du lieu ra ngoai
echo ====================================================================
echo.

REM 1. Tim Python 3.10+
set "PY_CMD="
where py >nul 2>&1
if %errorlevel%==0 (
    py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if !errorlevel!==0 set "PY_CMD=py -3"
)
if not defined PY_CMD (
    where python >nul 2>&1
    if %errorlevel%==0 (
        python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
        if !errorlevel!==0 set "PY_CMD=python"
    )
)

if not defined PY_CMD (
    echo [LOI] Khong tim thay Python 3.10 tro len tren may.
    echo Vui long tai va cai dat Python tai: https://www.python.org/downloads/
    echo (Nho tick chon "Add Python to PATH" khi cai dat)
    echo.
    pause
    exit /b 1
)

REM 2. Tao moi truong ao .venv neu chua co
if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao moi truong ao Python (.venv)...
    %PY_CMD% -m venv .venv
    if !errorlevel! neq 0 (
        echo [LOI] Khong the tao moi truong ao .venv.
        pause
        exit /b 1
    )
)

set "VENV_PY=.venv\Scripts\python.exe"

REM 3. Cai thu vien neu chua du (chi chay 1 lan dau)
"%VENV_PY%" -c "import fastapi, uvicorn, torch, transformers, pypdf" >nul 2>&1
if %errorlevel% neq 0 (
    echo [2/3] Lan chay dau tien: dang cai dat thu vien can thiet...
    "%VENV_PY%" -m pip install --upgrade pip

    where nvidia-smi >nul 2>&1
    if !errorlevel!==0 (
        echo [GPU] Phat hien card NVIDIA - dang cai PyTorch ho tro CUDA...
        "%VENV_PY%" -m pip install torch --index-url https://download.pytorch.org/whl/cu126
    ) else (
        echo [CPU] Khong phat hien GPU NVIDIA - dang cai PyTorch ban CPU gon nhe...
        "%VENV_PY%" -m pip install torch --index-url https://download.pytorch.org/whl/cpu
    )

    if !errorlevel! neq 0 (
        echo [CANH BAO] Cai PyTorch tu index rieng khong thanh cong, thu cai tu PyPI mac dinh...
        "%VENV_PY%" -m pip install torch
    )

    echo [2/3] Dang cai dat FastAPI, Transformers va cong cu doc tai lieu...
    "%VENV_PY%" -m pip install -r requirements.txt
    if !errorlevel! neq 0 (
        echo [LOI] Cai dat thu vien that bai. Vui long kiem tra ket noi mang.
        pause
        exit /b 1
    )
) else (
    echo [OK] Moi truong Python da san sang.
)

echo.
echo [3/3] Dang khoi chay Tro Ly AI Noi Bo...
echo (Lan hoi AI dau tien se tu dong tai model vao thu muc ./models, sau do chay 100%% offline)
echo.

"%VENV_PY%" launcher.py %*
set "EXIT_CODE=%errorlevel%"
if %EXIT_CODE% neq 0 (
    echo.
    echo [THONG BAO] Ung dung ket thuc voi ma loi %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%
