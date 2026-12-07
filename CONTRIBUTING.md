# Hướng dẫn Đóng góp (Contributing Guide)

Cảm ơn bạn đã quan tâm và muốn đóng góp cho **Trợ Lý AI Nội Bộ Doanh Nghiệp**!

## Quy tắc an toàn trước khi tạo Pull Request
1. **Tuyệt đối không commit dữ liệu nhạy cảm:**
   - Không commit file `.env`, chứng chỉ TLS (`*.key`, `*.pem`, `*.crt`), cơ sở dữ liệu cục bộ (`data/app.db`, `*.sqlite3`), bản sao lưu (`backups/`) hay trọng số mô hình (`models/`).
   - Không commit tài liệu nội bộ thật của công ty; chỉ dùng tài liệu giả lập trong `data/docs/`.
2. **Giữ nguyên nguyên tắc 100% Offline & Không CDN:**
   - Không thêm liên kết CDN ngoài, font ngoài hay script theo dõi vào `app/static/index.html`.
3. **Kiểm tra bảo mật và kiểm thử:**
   - Chạy kiểm tra cú pháp và bảo mật trước khi gửi PR:
     ```bash
     python -m py_compile launcher.py app/*.py
     ```
   - Chạy các kịch bản kiểm thử liên quan trong `scripts/` (ví dụ `scripts/test_pilot_hardening.py`).

## Quy trình đóng góp
1. Fork repository và tạo nhánh mới từ `main` (ví dụ: `git checkout -b feat/ten-tinh-nang`).
2. Viết mã nguồn rõ ràng, có chú thích ngắn gọn cho phần logic phức tạp.
3. Đảm bảo GitHub Actions (`CI & Security Audit`) vượt qua toàn bộ kiểm tra.
4. Mở Pull Request mô tả rõ thay đổi và cách kiểm thử.

## Báo cáo lỗ hổng bảo mật
Nếu phát hiện vấn đề liên quan đến bảo mật, vui lòng không mở Issue công khai mà làm theo hướng dẫn trong [SECURITY.md](SECURITY.md).
