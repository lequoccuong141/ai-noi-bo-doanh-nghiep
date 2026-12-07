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

set "VENV_PY=.venv\Scripts\python.exe"
if exist "%VENV_PY%" goto :check_deps

REM 1. Tim Python 3.10+ neu chua co .venv
set "PY_CMD="

where py >nul 2>&1
if errorlevel 1 goto :try_python
py -3 -c "import sys; raise SystemExit(0 if sys.version_info.major >= 3 and sys.version_info.minor >= 10 else 1)" >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"

:try_python
if defined PY_CMD goto :create_venv
where python >nul 2>&1
if errorlevel 1 goto :no_python
python -c "import sys; raise SystemExit(0 if sys.version_info.major >= 3 and sys.version_info.minor >= 10 else 1)" >nul 2>&1
if not errorlevel 1 set "PY_CMD=python"

:no_python
if defined PY_CMD goto :create_venv
echo [LOI] Khong tim thay Python 3.10 tro len tren may.
echo Vui long tai va cai dat Python tai: https://www.python.org/downloads/
echo Luu y: Tick chon "Add Python to PATH" khi cai dat.
echo.
pause
exit /b 1

:create_venv
echo [1/3] Dang tao moi truong ao Python .venv...
%PY_CMD% -m venv .venv
if errorlevel 1 (
    echo [LOI] Khong the tao moi truong ao .venv.
    pause
    exit /b 1
)

:check_deps
"%VENV_PY%" -c "import importlib.util, sys; mods=['fastapi','uvicorn','torch','transformers','pypdf']; sys.exit(0 if all(importlib.util.find_spec(m) for m in mods) else 1)" >nul 2>&1
if not errorlevel 1 (
    echo [OK] Moi truong Python da san sang.
    goto :run_app
)

echo [2/3] Lan chay dau tien: dang cai dat thu vien can thiet...
"%VENV_PY%" -m pip install --upgrade pip

where nvidia-smi >nul 2>&1
if not errorlevel 1 goto :install_cuda

echo [CPU] Khong phat hien GPU NVIDIA - dang cai PyTorch ban CPU gon nhe...
"%VENV_PY%" -m pip install torch --index-url https://download.pytorch.org/whl/cpu
goto :after_torch

:install_cuda
echo [GPU] Phat hien card NVIDIA - dang cai PyTorch ho tro CUDA...
"%VENV_PY%" -m pip install torch --index-url https://download.pytorch.org/whl/cu126

:after_torch
if errorlevel 1 (
    echo [CANH BAO] Cai PyTorch tu index rieng khong thanh cong, thu cai tu PyPI mac dinh...
    "%VENV_PY%" -m pip install torch
)

echo [2/3] Dang cai dat FastAPI, Transformers va cong cu doc tai lieu...
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [LOI] Cai dat thu vien that bai. Vui long kiem tra ket noi mang.
    pause
    exit /b 1
)

:run_app
echo.
echo [3/3] Dang khoi chay Tro Ly AI Noi Bo...
echo Lan hoi AI dau tien se tu dong tai model vao thu muc ./models, sau do chay 100%% offline.
echo.

"%VENV_PY%" launcher.py %*
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo.
    echo [THONG BAO] Ung dung ket thuc voi ma loi %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%
