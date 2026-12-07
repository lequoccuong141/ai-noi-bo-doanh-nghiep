"""1-Click Local Desktop & Web Launcher for Trợ Lý AI Nội Bộ Doanh Nghiệp.

Chức năng:
- Tự động khởi tạo file `.env` với `JWT_SECRET_KEY` ngẫu nhiên an toàn nếu chưa có.
- Tự động chọn cổng trống trên `127.0.0.1` (mặc định 8000) để không xung đột ứng dụng khác.
- Khởi chạy FastAPI backend cục bộ (`127.0.0.1`, tuyệt đối không mở ra Internet).
- Mở giao diện ở chế độ cửa sổ Desktop độc lập (App Mode qua Edge/Chrome, không thanh địa chỉ)
  hoặc trình duyệt web thông thường (`--web`).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
ENV_EXAMPLE = BASE_DIR / ".env.example"


def ensure_env_file(demo_mode: bool = True) -> bool:
    """Tạo file .env từ .env.example nếu chưa tồn tại, kèm JWT_SECRET_KEY ngẫu nhiên."""
    if ENV_FILE.exists():
        return False

    if ENV_EXAMPLE.exists():
        content = ENV_EXAMPLE.read_text(encoding="utf-8")
    else:
        content = (
            "MODELS_DIR=./models\n"
            "OFFLINE_MODE=false\n"
            "JWT_SECRET_KEY=change-this-to-a-long-random-secret-at-least-32-chars\n"
            "DEMO_MODE=false\n"
        )

    random_secret = secrets.token_urlsafe(48)
    content = content.replace(
        "JWT_SECRET_KEY=change-this-to-a-long-random-secret-at-least-32-chars",
        f"JWT_SECRET_KEY={random_secret}",
    )

    if demo_mode:
        content = content.replace("DEMO_MODE=false", "DEMO_MODE=true")

    ENV_FILE.write_text(content, encoding="utf-8")
    return True


def find_free_port(host: str, preferred_port: int, max_tries: int = 20) -> int:
    """Tìm cổng trống bắt đầu từ preferred_port trên địa chỉ loopback."""
    for port in range(preferred_port, preferred_port + max_tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"Khong tim thay cong trong trong khoang {preferred_port}-{preferred_port + max_tries - 1}.")


def _find_app_mode_browser() -> str | None:
    """Tìm trình duyệt hỗ trợ cờ --app= để mở dạng cửa sổ Desktop gọn gàng."""
    system = platform.system()

    if system == "Windows":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "BraveSoftware/Brave-Browser/Application/brave.exe",
        ]
        for path in candidates:
            if path.is_file():
                return str(path)
        for name in ("msedge", "chrome", "brave"):
            found = shutil.which(name)
            if found:
                return found
        return None

    if system == "Darwin":
        candidates = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
        ]
        for path in candidates:
            if path.is_file():
                return str(path)
        return None

    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "brave-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def open_ui(url: str, mode: str = "desktop") -> None:
    """Mở giao diện theo chế độ desktop (--app) hoặc trình duyệt web thông thường."""
    if mode == "desktop":
        browser_bin = _find_app_mode_browser()
        if browser_bin:
            try:
                subprocess.Popen(
                    [
                        browser_bin,
                        f"--app={url}",
                        "--window-size=1280,840",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                print(f"[Launcher] Da mo cua so Desktop App tai: {url}")
                return
            except OSError:
                pass

    webbrowser.open(url)
    print(f"[Launcher] Da mo trinh duyet tai: {url}")


def wait_and_open(url: str, mode: str, stop_event: threading.Event, timeout_seconds: int = 120) -> None:
    """Chờ backend phản hồi /api/health rồi mới mở giao diện."""
    health_url = f"{url}/api/health"
    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline and not stop_event.is_set():
        try:
            with urllib.request.urlopen(health_url, timeout=2) as resp:  # noqa: S310 (localhost URL only)
                if resp.status == 200:
                    open_ui(url, mode=mode)
                    return
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(0.5)

    if not stop_event.is_set():
        print(f"[Launcher] Backend dang khoi dong lau hon du kien. Ban co the mo thu cong: {url}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Khởi chạy Trợ Lý AI Nội Bộ Doanh Nghiệp (Local Desktop / Web App)."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Địa chỉ lắng nghe cục bộ (mặc định: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Cổng ưu tiên (mặc định: 8000)")
    parser.add_argument(
        "--web",
        action="store_true",
        help="Mở bằng tab trình duyệt web thông thường thay vì cửa sổ Desktop App.",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Chỉ chạy máy chủ backend, không tự mở cửa sổ giao diện.",
    )
    parser.add_argument(
        "--prod",
        action="store_true",
        help="Khởi tạo .env ở chế độ Production (DEMO_MODE=false) nếu chưa có .env.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    created_env = ensure_env_file(demo_mode=not args.prod)
    if created_env:
        mode_label = "DEMO (co san tai khoan dung thu)" if not args.prod else "PRODUCTION (chi tao tai khoan admin)"
        print(f"[Launcher] Da tu dong tao file .env voi JWT_SECRET_KEY ngau nhien | Che do: {mode_label}")
        if not args.prod:
            print("[Launcher] Luu y: Truoc khi trien khai that cho cong ty, hay dat DEMO_MODE=false trong .env.")

    port = find_free_port(args.host, args.port)
    url = f"http://{args.host}:{port}"

    print("=" * 68)
    print("  TRO LY AI NOI BO DOANH NGHIEP (100% Local AI + RAG + RBAC)")
    print(f"  Dia chi cuc bo : {url}")
    print(f"  Che do hien thi: {'Web Browser' if args.web else ('Headless' if args.no_browser else 'Desktop App Window')}")
    print("  Nhan Ctrl+C trong cua so nay de dung ung dung an toan.")
    print("=" * 68)

    stop_event = threading.Event()
    if not args.no_browser:
        ui_mode = "web" if args.web else "desktop"
        opener = threading.Thread(
            target=wait_and_open,
            args=(url, ui_mode, stop_event),
            daemon=True,
        )
        opener.start()

    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        args.host,
        "--port",
        str(port),
    ]

    proc = subprocess.Popen(cmd, cwd=str(BASE_DIR))
    try:
        return proc.wait()
    except KeyboardInterrupt:
        print("\n[Launcher] Dang dung may chu cuc bo...")
        stop_event.set()
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        return 0
    finally:
        stop_event.set()


if __name__ == "__main__":
    raise SystemExit(main())
