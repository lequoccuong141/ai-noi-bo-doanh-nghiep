# Quy trình vận hành VPN, sao lưu và xử lý sự cố (Tài liệu nội bộ Phòng IT)

## 1. Cấu hình cổng VPN quản trị
- Cổng VPN nội bộ dành cho kỹ sư hệ thống đặt tại máy chủ `vpn-gw-01.corp.local` (WireGuard UDP cổng **51820**).
- Mọi tài khoản quản trị hệ thống bắt buộc bật **xác thực 2 lớp (2FA/TOTP)** và xoay vòng khóa truy cập mỗi **90 ngày**.

## 2. Lịch sao lưu (Backup) máy chủ nội bộ
- **Cơ sở dữ liệu nghiệp vụ & SQLite/PostgreSQL**: sao lưu tự động hàng ngày lúc **02:00 sáng** sang ổ NAS dự phòng (`nas-backup-02.corp.local`), lưu giữ **30 bản gần nhất**.
- **Kho vector Qdrant và tài liệu gốc**: chụp snapshot định kỳ mỗi **Chủ nhật lúc 03:00 sáng**, kiểm tra khôi phục thử (restore drill) mỗi quý 1 lần.

## 3. Quy trình ứng phó sự cố mức độ nghiêm trọng (P1)
- Thời gian phản hồi ban đầu (MTTA): tối đa **15 phút** kể từ khi nhận cảnh báo.
- Trong vòng **1 giờ**, kỹ sư trực phải cập nhật nguyên nhân sơ bộ lên kênh `#it-incident` và báo cáo Trưởng phòng IT.
