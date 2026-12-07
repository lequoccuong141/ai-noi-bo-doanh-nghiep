# [NỘI BỘ - PHÒNG IT] Quy trình Cấu hình VPN, Tường lửa và Sao lưu Máy chủ AI

> Tài liệu kỹ thuật chỉ dành cho Phòng CNTT (IT) và Quản trị viên hệ thống.

## 1. Quy chuẩn truy cập VPN nội bộ
- Toàn bộ dịch vụ nội bộ (bao gồm hệ thống Trợ lý AI tại cổng `8000`) chỉ được lắng nghe trong dải mạng LAN `10.20.0.0/16` và không được NAT mở cổng trực tiếp ra Internet.
- Nhân viên truy cập từ xa bắt buộc kết nối qua máy chủ WireGuard VPN tại địa chỉ cổng UDP `51820` với xác thực khóa riêng theo từng thiết bị và chứng thực 2 lớp (2FA).

## 2. Lịch sao lưu và phục hồi (Backup & DR)
- Cơ sở dữ liệu người dùng và lịch sử chat (`app.db` / PostgreSQL) được sao lưu tự động hàng ngày lúc **02:00 sáng** sang máy chủ NAS dự phòng tại tầng 4.
- Kho vector Qdrant được chụp snapshot định kỳ mỗi tối Chủ Nhật lúc **03:00 sáng** và lưu giữ tối thiểu 4 phiên bản gần nhất.
- Quy định về log bảo mật: hệ thống tuyệt đối không ghi nội dung câu hỏi chứa dữ liệu nhạy cảm hay mật khẩu vào tệp log văn bản thuần.
