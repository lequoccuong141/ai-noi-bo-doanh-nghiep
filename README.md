# 🤖 Trợ Lý AI Nội Bộ Doanh Nghiệp (Local Desktop & Web App)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/downloads/)
[![100% Local & Offline](https://img.shields.io/badge/Privacy-100%25%20Local%20%26%20Offline-2ea44f.svg)](SECURITY.md)
[![Security Policy](https://img.shields.io/badge/Security-SECURITY.md-orange.svg)](SECURITY.md)

Hệ thống **Trợ lý AI hỏi đáp tài liệu nội bộ** chạy **100% cục bộ trên máy cá nhân hoặc máy chủ nội bộ** (Embedded Python AI: PyTorch + Hugging Face Transformers + RAG + RBAC) — **không cần Ollama, không cần API key bên ngoài, không gửi dữ liệu ra Internet**.

> **Minh bạch tuyệt đối:** Dự án phát hành **100% mã nguồn mở thuần Python/HTML**, không đóng gói file `.exe` đóng kín để bất kỳ ai cũng có thể đọc mã nguồn, kiểm chứng bảo mật và tự chạy chỉ bằng **1 cú nhấp chuột** (Windows) hoặc **1 dòng lệnh** (macOS/Linux/Docker).

---

## ⚡ Chạy thử siêu nhanh (1-Click Quickstart)

Chỉ cần máy có sẵn **Python 3.10 trở lên** (tải tại [python.org](https://www.python.org/downloads/)).

### 🪟 Windows (Nháy đúp để chạy dạng Desktop App)
1. Tải mã nguồn về máy (`git clone` hoặc bấm **Code → Download ZIP** trên GitHub và giải nén).
2. Nháy đúp vào file **`start_windows.bat`**.
3. Script sẽ tự động:
   - Tạo môi trường ảo `.venv` gọn gàng (không làm bẩn Python hệ thống).
   - Tự phát hiện GPU NVIDIA (cài PyTorch CUDA) hoặc máy không có GPU (cài PyTorch CPU gọn nhẹ).
   - Tự sinh file `.env` với khóa `JWT_SECRET_KEY` ngẫu nhiên an toàn và bật sẵn chế độ dùng thử (`DEMO_MODE=true`).
   - Khởi động máy chủ cục bộ `127.0.0.1` và **tự mở cửa sổ Desktop App độc lập** (không thanh địa chỉ, giao diện như ứng dụng cài đặt).

### 🍎 macOS / 🐧 Linux (1 dòng lệnh)
```bash
chmod +x start_mac_linux.sh
./start_mac_linux.sh
```

### Tùy chọn khởi chạy nâng cao
Bạn có thể truyền thêm cờ cho `start_windows.bat`, `start_mac_linux.sh` hoặc `python launcher.py`:
- `--web`: Mở trong tab trình duyệt web thông thường thay vì cửa sổ Desktop App.
- `--port 8080`: Chọn cổng ưu tiên (mặc định `8000`, tự đổi cổng trống nếu bị trùng).
- `--prod`: Khởi tạo `.env` ở chế độ Production (`DEMO_MODE=false`, chỉ tạo 1 tài khoản `admin`).
- `--no-browser`: Chỉ chạy backend cục bộ, không tự mở cửa sổ giao diện.

> **Lưu ý lần chạy đầu tiên:** Khi bạn đặt câu hỏi đầu tiên cho AI, hệ thống sẽ tự tải 2 mô hình mã nguồn mở (`Qwen/Qwen2.5-1.5B-Instruct` và `intfloat/multilingual-e5-small`) vào thư mục `./models/`. Từ lần sau trở đi, bạn có thể đặt `OFFLINE_MODE=true` trong `.env` để chạy **100% ngoại tuyến không cần Internet**.

---

## 🧪 Tài khoản dùng thử (Demo Mode)

Khi chạy lần đầu bằng `start_windows.bat` hoặc `start_mac_linux.sh`, hệ thống tự nạp sẵn các tài liệu mẫu trong `data/docs/` (công khai, HR, IT, Tài chính) và tạo 5 tài khoản dùng thử để bạn kiểm chứng phân quyền **RBAC**:

| Tài khoản | Mật khẩu mặc định | Phòng ban | Quyền truy cập tài liệu |
| :--- | :--- | :--- | :--- |
| `nhanvien` | `NhanVien@123` | Kinh doanh | Chỉ tài liệu `public` |
| `hr` | `Hr@123456` | Nhân sự (HR) | `public` + `hr` |
| `it` | `It@123456` | CNTT (IT) | `public` + `it` |
| `finance` | `Finance@123` | Tài chính | `public` + `finance` |
| `admin` | `Admin@123` | Quản trị | Toàn bộ tài liệu + Trang Quản trị (Upload tài liệu, Quản lý tài khoản, Duyệt tự học) |

> ⚠️ **Cảnh báo bảo mật:** Các mật khẩu trên **chỉ dành cho mục đích chạy thử cục bộ (`DEMO_MODE=true`)**. Trước khi triển khai thật cho công ty, **bắt buộc đặt `DEMO_MODE=false`** trong `.env` và xóa file `data/app.db` cũ để hệ thống chỉ tạo duy nhất tài khoản `admin` với mật khẩu ngẫu nhiên bắt buộc đổi ngay lần đầu đăng nhập.

---

## 🛡️ Minh bạch & Bảo mật (Transparency & Security)

Dự án được thiết kế theo nguyên tắc **Security by Default** và **Zero Telemetry**:
- **Không gửi dữ liệu ra ngoài:** Toàn bộ suy luận LLM, vector embedding, cơ sở dữ liệu người dùng (`SQLite`) và kho vector đều nằm trên máy cục bộ. Hỗ trợ `OFFLINE_MODE=true` để chặn hoàn toàn kết nối Hugging Face sau khi tải model.
- **Giao diện 100% nội bộ:** `app/static/index.html` không tải bất kỳ script, font hay thư viện CDN ngoài nào, không có tracker hay analytics.
- **Xác thực & Chống dò mật khẩu:** Băm mật khẩu `PBKDF2-SHA256`, phiên đăng nhập `JWT HS256`, tự động khóa tạm `15` phút sau `5` lần nhập sai mật khẩu (`HTTP 429`).
- **Phân quyền RBAC tại tầng truy xuất:** Bộ lọc `allowed_roles` được áp dụng **trước** khi tính tương đồng cosine và đưa ngữ cảnh vào LLM — nhân viên phòng ban này không thể hỏi hoặc trích xuất tài liệu mật của phòng ban khác.
- **Kiểm tra tự động trên GitHub Actions:** Mỗi bản cập nhật đều được quét tĩnh bảo mật bằng **Bandit**, kiểm tra rò rỉ khóa bí mật (**Gitleaks**), và chạy kiểm thử tự động.

👉 Xem chi tiết kiến trúc bảo mật, danh sách kiểm tra triển khai thực tế và quy trình báo cáo lỗ hổng tại **[SECURITY.md](SECURITY.md)**.

---

## ✨ Tính năng chính

- **2 chế độ trả lời thông minh:**
  - ✨ **Thông minh:** Kết hợp tra cứu tài liệu nội bộ (RAG) + trợ lý AI tổng quát.
  - 🔒 **Chỉ tài liệu nội bộ:** Chỉ trả lời dựa trên tài liệu công ty, chống bịa đặt khi không tìm thấy nguồn, kèm thẻ trích dẫn nguồn mở rộng được.
- **Quản trị ngay trên giao diện web (Admin):**
  - 📁 **Quản lý tài liệu:** Tải lên / xóa `.pdf`, `.docx`, `.md`, `.txt` theo phòng ban (`public`, `hr`, `it`, `finance`) và nạp lại kho tri thức ngay trên web.
  - 👥 **Quản lý tài khoản:** Tạo nhân viên mới, đặt lại mật khẩu, khóa ngay tài khoản nghỉ việc (thu hồi phiên đăng nhập tức thì).
  - 🧠 **Duyệt tự học & Phản hồi:** Đánh giá 👍/👎 của nhân viên đi vào hàng chờ duyệt; chỉ khi Admin bấm **✅ Duyệt** câu trả lời mới vào Semantic Cache dùng chung.
- **Bảo vệ tài nguyên (`Queue Guard`):** Giới hạn số lượt sinh câu trả lời đồng thời (`MAX_CONCURRENT_LLM_REQUESTS`) và độ dài hàng đợi (`MAX_QUEUE_SIZE`, trả `HTTP 429` khi quá tải) để bảo vệ RAM/VRAM.

---

## 🐳 Triển khai máy chủ công ty bằng Docker Compose (kèm HTTPS nội bộ)

1. Tạo file `.env` từ mẫu và sinh `JWT_SECRET_KEY` mạnh (tối thiểu 32 ký tự):
   ```bash
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
2. Đặt `DEMO_MODE=false`, `OFFLINE_MODE=true` (sau khi chép thư mục `models/` vào máy chủ) và `BIND_HOST=<IP_LAN_HOAC_VPN>` trong `.env`.
3. Tạo chứng chỉ TLS nội bộ (hoặc chép chứng chỉ nội bộ vào `deploy/nginx/certs/`):
   ```bash
   ./deploy/nginx/generate_self_signed_cert.sh ai.corp.local 10.10.0.25
   ```
4. Khởi chạy:
   - **Máy chủ CPU + HTTPS Nginx:**
     ```bash
     docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build
     ```
   - **Máy chủ có GPU NVIDIA + HTTPS Nginx:**
     ```bash
     docker compose -f docker-compose.yml -f docker-compose.gpu.yml -f docker-compose.https.yml up -d --build
     ```

---

## 📁 Cấu trúc dự án

```text
.
├── launcher.py                 # Trình khởi chạy Desktop App / Local Web (tự tạo .env, chọn cổng trống)
├── start_windows.bat           # 1-Click chạy trên Windows
├── start_mac_linux.sh          # 1-Click chạy trên macOS / Linux
├── app/
│   ├── main.py                 # FastAPI backend, API routes & security headers
│   ├── auth.py                 # PBKDF2-SHA256, JWT HS256, chống brute-force
│   ├── db.py                   # SQLite users, conversations, verified_qa
│   ├── ai_engine.py            # Embedded PyTorch LLM & Embedding engine
│   ├── rag.py                  # Truy xuất tài liệu RAG + RBAC + chống bịa đặt
│   ├── vector_store.py         # Kho vector SQLite+NumPy (local) / Qdrant REST (Docker)
│   ├── document_loader.py      # Đọc & cắt đoạn .pdf, .docx, .md, .txt
│   ├── learning.py             # Hàng chờ duyệt Semantic Cache tự học
│   ├── queue_guard.py          # Giới hạn đồng thời & hàng đợi LLM
│   └── static/index.html       # Giao diện Web 100% offline (không CDN)
├── data/docs/                  # Tài liệu mẫu theo phòng ban (public, hr, it, finance)
├── deploy/nginx/               # Cấu hình Reverse Proxy HTTPS nội bộ
├── scripts/                    # Bộ kiểm thử tự động & sao lưu dữ liệu
├── .github/workflows/          # CI & Quét bảo mật tự động trên GitHub
├── SECURITY.md                 # Chính sách & kiến trúc bảo mật minh bạch
├── CONTRIBUTING.md             # Hướng dẫn đóng góp mã nguồn
└── LICENSE                     # Giấy phép mã nguồn mở MIT
```

---

## 🧪 Bộ kiểm thử & Sao lưu

```powershell
# Kiểm thử tự động
.\.venv\Scripts\python.exe scripts\test_llm.py
.\.venv\Scripts\python.exe scripts\ingest_docs.py
.\.venv\Scripts\python.exe scripts\test_rag.py
.\.venv\Scripts\python.exe scripts\test_api.py
.\.venv\Scripts\python.exe scripts\test_concurrency.py
.\.venv\Scripts\python.exe scripts\test_pilot_hardening.py

# Sao lưu cơ sở dữ liệu & tài liệu
.\.venv\Scripts\python.exe scripts\backup.py
```

---

## 📄 Giấy phép (License)

Dự án được phát hành theo giấy phép **[MIT License](LICENSE)** — bạn được tự do sử dụng, chỉnh sửa và triển khai cho mục đích cá nhân hoặc doanh nghiệp.
