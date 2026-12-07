# Security Policy & Transparency Guide (Chính sách Bảo mật & Minh bạch)

Tài liệu này mô tả các cơ chế bảo mật, cam kết quyền riêng tư và quy trình báo cáo lỗ hổng của dự án **Trợ Lý AI Nội Bộ Doanh Nghiệp**.

---

## 1. Phiên bản được hỗ trợ (Supported Versions)

| Phiên bản | Trạng thái hỗ trợ bảo mật |
| :--- | :--- |
| `1.1.x` (nhánh `main`) | ✅ Đang hỗ trợ tích cực |
| `< 1.1.0` | ❌ Không còn hỗ trợ |

---

## 2. Báo cáo lỗ hổng bảo mật (Reporting a Vulnerability)

**Vui lòng KHÔNG mở Issue công khai trên GitHub cho các lỗ hổng bảo mật.**

Nếu bạn phát hiện lỗ hổng bảo mật (ví dụ: vượt qua phân quyền RBAC, lộ thông tin xác thực, lỗ hổng tải tệp, hoặc lỗi trong phụ thuộc):
1. Sử dụng tính năng **GitHub Private Vulnerability Reporting** trong tab **Security → Advisories → Report a vulnerability** của repository này.
2. Cung cấp mô tả chi tiết: các bước tái hiện, mức độ ảnh hưởng và đề xuất khắc phục (nếu có).
3. Nhóm duy trì cam kết phản hồi xác nhận trong vòng **48 giờ** và phối hợp phát hành bản vá trước khi công bố công khai.

---

## 3. Cam kết Minh bạch & Không Thu Thập Dữ Liệu (Zero-Telemetry)

Dự án được thiết kế để người dùng và đội ngũ bảo mật doanh nghiệp có thể **kiểm chứng độc lập 100%**:

- **100% Mã nguồn mở, không file nhị phân đóng kín:** Không phân phối file `.exe` hay binary không rõ nguồn gốc. Toàn bộ logic khởi chạy nằm trong `launcher.py`, `start_windows.bat` và `start_mac_linux.sh`.
- **Chỉ lắng nghe cục bộ mặc định:** `launcher.py` và `docker-compose.yml` mặc định chỉ bind vào `127.0.0.1` (loopback), tuyệt đối không tự mở cổng ra mạng công cộng.
- **Không gửi dữ liệu ra ngoài:**
  - Mô hình LLM và Embedding chạy trực tiếp trong tiến trình Python cục bộ.
  - Khi đặt `OFFLINE_MODE=true` (sau lần tải model đầu tiên từ Hugging Face), ứng dụng hoạt động **100% ngoại tuyến** và không thực hiện bất kỳ kết nối mạng ra ngoài nào.
  - Giao diện web (`app/static/index.html`) không nhúng CDN, font ngoài, hay mã theo dõi (analytics/telemetry).
- **Nhật ký bảo vệ quyền riêng tư:** Log máy chủ chỉ ghi siêu dữ liệu kỹ thuật (`user_id`, `conv_id`, `found`, `elapsed`), **không ghi nội dung câu hỏi hay câu trả lời** của người dùng.

---

## 4. Các lớp bảo vệ kỹ thuật (Security Controls)

| Lớp bảo vệ | Cơ chế triển khai trong mã nguồn | Tệp liên quan |
| :--- | :--- | :--- |
| **Lưu trữ mật khẩu** | Băm `PBKDF2-SHA256` kèm salt ngẫu nhiên và so sánh hằng thời gian (`hmac.compare_digest`) | `app/auth.py` |
| **Phiên đăng nhập** | `JWT HS256` ký bằng `JWT_SECRET_KEY` (tự sinh 64 ký tự ngẫu nhiên khi tạo `.env`), kiểm tra `is_active` trực tiếp từ DB để thu hồi tức thì khi khóa tài khoản | `app/auth.py`, `app/main.py` |
| **Chống dò mật khẩu** | Khóa tạm đăng nhập `15` phút sau `5` lần sai liên tiếp (`HTTP 429`) | `app/auth.py` |
| **Chính sách mật khẩu** | Bắt buộc ≥ 8 ký tự gồm chữ HOA, chữ thường và chữ số; ép đổi mật khẩu lần đầu cho tài khoản `admin` ở chế độ Production | `app/auth.py`, `app/db.py` |
| **Phân quyền RAG (RBAC)** | Lọc `allowed_roles` ngay tại tầng truy xuất vector (fail-closed) trước khi đưa tài liệu vào prompt LLM | `app/document_loader.py`, `app/vector_store.py`, `app/rag.py` |
| **Duyệt tri thức tự học** | Phản hồi 👍 của nhân viên chỉ đưa vào hàng chờ (`pending`); chỉ `admin` mới có quyền phê duyệt vào Semantic Cache dùng chung | `app/learning.py`, `app/main.py` |
| **Bảo vệ tải tệp lên** | Giới hạn dung lượng (`MAX_UPLOAD_MB`), kiểm tra danh sách đuôi tệp hợp lệ (`.pdf`, `.docx`, `.md`, `.txt`) và chuẩn hóa tên tệp chống Path Traversal | `app/main.py` |
| **HTTP Security Headers** | Thiết lập `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy` | `app/main.py` |
| **Chống quá tải DoS cục bộ** | Hàng đợi `LLMQueueGuard` giới hạn số lượt sinh đồng thời và độ dài hàng đợi (`HTTP 429`) | `app/queue_guard.py` |

---

## 5. Kiểm chứng tự động trên GitHub (Automated Verification)

Repository cấu hình sẵn các kiểm tra bảo mật công khai trong `.github/`:
- **Bandit SAST (`.github/workflows/ci-security.yml`):** Quét tĩnh toàn bộ mã nguồn Python (`app/` và `launcher.py`) để phát hiện lỗi bảo mật phổ biến.
- **Gitleaks Secret Scan:** Quét tự động để đảm bảo không có khóa bí mật, mật khẩu thật hay token nào bị đẩy nhầm lên GitHub.
- **Dependabot (`.github/dependabot.yml`):** Tự động cảnh báo và đề xuất cập nhật khi các thư viện Python hoặc GitHub Actions có lỗ hổng CVE mới.

---

## 6. Danh sách kiểm tra trước khi triển khai thật cho Doanh nghiệp (Production Hardening Checklist)

Trước khi đưa hệ thống vào sử dụng nội bộ chính thức, quản trị viên cần đảm bảo:
- [ ] Đặt `DEMO_MODE=false` trong `.env` (và xóa `data/app.db` cũ nếu trước đó từng chạy Demo).
- [ ] Tạo `JWT_SECRET_KEY` ngẫu nhiên độ dài ≥ 32 ký tự (`python -c "import secrets; print(secrets.token_urlsafe(48))"`).
- [ ] Đăng nhập `admin` lần đầu và đổi mật khẩu ngay lập tức.
- [ ] Đặt `OFFLINE_MODE=true` sau khi đã chép sẵn thư mục `models/` lên máy chủ.
- [ ] Triển khai sau Reverse Proxy **HTTPS** (`docker-compose.https.yml`) với chứng chỉ TLS nội bộ và chỉ lắng nghe trên IP LAN/VPN (`BIND_HOST`), **không mở cổng ra Internet công cộng**.
- [ ] Thiết lập sao lưu định kỳ (`scripts/backup.py`) và tường lửa chặn kết nối đi ra ngoài (egress firewall) cho container `ai-backend` nếu cần đảm bảo cô lập mạng tuyệt đối.
