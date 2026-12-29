# Tài liệu đồ án B16 (nhóm 8)

| Tệp | Nội dung | Dùng cho mục báo cáo |
|-----|----------|----------------------|
| [SPEC.md](SPEC.md) | Bài toán, 5 chức năng có tiêu chí đo được, yêu cầu phi chức năng, lỗi cài sẵn v0/v1 | 1, 2, 9 |
| [PROTOCOL.md](PROTOCOL.md) | Định khung, loại thông điệp, mã lỗi, timeout, kênh UDP, cách phân loại phản ứng, API dashboard | 3, 4 |
| [TASKS.md](TASKS.md) | Chia việc 4 tuần cho 4 vai trò | 10 (bảng phân công) |
| [README_DRIVE_TEMPLATE.txt](README_DRIVE_TEMPLATE.txt) | Mẫu `README.txt` trong thư mục Drive | Hồ sơ nộp |

## Báo cáo kỹ thuật: 10 mục bắt buộc (theo trang Moodle)

| Mục | Nội dung bắt buộc | Lấy từ đâu trong repo |
|-----|-------------------|-----------------------|
| 1. Tóm tắt | Bài toán, giải pháp, kết quả đo chính (≤ 1 trang) | Số liệu `results/` |
| 2. Bài toán và yêu cầu | Người dùng, 5 chức năng có tiêu chí đo được, yêu cầu phi chức năng | SPEC mục 1–3 |
| 3. Kiến trúc hệ thống | Sơ đồ thành phần, sơ đồ tuần tự, lý do chọn TCP/UDP và REST/WebSocket | README, PROTOCOL mục 8, SPEC mục 6 |
| 4. Thiết kế giao thức | Định khung, loại thông điệp, mã lỗi, timeout, thử lại; ảnh Wireshark | PROTOCOL mục 2–7, 10 |
| 5. Tích hợp AI | Mô hình, cách gọi, xử lý khi AI lỗi/chậm, chi phí token | `loadfuzz/ai/`, `python -m loadfuzz gen` |
| 6. Bảo mật | TLS, xác thực, nơi lưu khóa, ca prompt injection và kết quả | `target/auth.py`, `loadfuzz/ai/guard.py`, `tests/test_ai_prompt_injection.py` |
| 7. Kiểm thử và đo kiểm | Bảng ca kiểm thử, số liệu ≥ 50 client, **số kết nối tối đa, độ trễ theo tải, danh sách lỗi và cách sửa** | `tests/`, `results/`, SPEC mục 4 |
| 8. Sử dụng AI có kiểm chứng | Nhật ký AI, lỗi trong mã do AI sinh mà nhóm phát hiện và cách sửa | `AI_LOG_B16_Nhom8.xlsx` |
| 9. Kết luận | Mức đạt so với tiêu chí mục 2, hạn chế, hướng phát triển | SPEC mục 2, 5 |
| 10. Tài liệu tham khảo và phụ lục | IEEE (RFC 8446 TLS 1.3, RFC 768 UDP, RFC 6455 WebSocket, tài liệu API), link GitHub, Drive, bảng phân công | |

## Hồ sơ nộp (hạn 23h59 ngày 15/02/2027)

- [ ] `BCKT_B16_Nhom8.docx`: đủ 10 mục, có sơ đồ kiến trúc, sơ đồ tuần tự, bảng số liệu đo
- [ ] `SLIDE_B16_Nhom8.pptx`: 10 đến 15 phút, có kiến trúc, giao thức, kết quả đo, phân công
- [ ] `AI_LOG_B16_Nhom8.xlsx` + tệp xuất phiên chat trong `03_AI_Log/`
- [ ] Link GitHub: README có hướng dẫn cài đặt, chạy; **mọi thành viên có commit**; không có khóa API, mật khẩu; repo riêng tư thì mời giảng viên làm collaborator
- [ ] `MANGUON_B16_Nhom8.zip` trên Drive: trùng commit cuối (ghi mã commit trong `README.txt`), không kèm `.env`, `.venv`, `certs/`, `data/users.json`, `results/`

Cấu trúc Drive: `B16_Nhom8/01_BaoCao`, `02_Slide`, `03_AI_Log`, `04_MaNguon`, `README.txt`.

Trước khi nộp: mở link Drive bằng cửa sổ ẩn danh; giải nén và làm theo README trên máy khác; quét khóa API; mỗi thành viên có tên trong bảng phân công và nhật ký AI.
