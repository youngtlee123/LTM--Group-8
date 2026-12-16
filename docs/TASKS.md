# TASKS: Kế hoạch 4 tuần cho 4 vai trò (đề B16, nhóm 8)

Mỗi việc làm xong trong **một buổi** (khoảng 3 đến 4 giờ), có **kiểm thử** hoặc **số liệu** kèm theo.
Mỗi việc là một nhánh `feature/xxx` (hoặc `fix/xxx`) và một PR, thêm Tle (`youngtlee123`) làm reviewer.
Đánh dấu `[x]` khi đã merge.

| Vai trò | Phụ trách | Thành viên |
|---------|-----------|------------|
| R1 | Giao thức và máy chủ mẫu (`common/`, `target/`) | |
| R2 | Sinh tải và dashboard (`client/`, `loadfuzz/load.py`, `loadfuzz/udp_load.py`, `dashboard/`) | |
| R3 | AI và bảo mật (`loadfuzz/ai/`, `target/auth.py`, TLS, prompt injection) | |
| R4 | Fuzzing, đo kiểm và báo cáo (`loadfuzz/mutators.py`, `loadfuzz/fuzz.py`, `tests/`, `docs/`) | |

Thành viên nhóm 8: Đào Lê Thông (nhóm trưởng), Nguyễn Hoàng Phú, Huỳnh Quốc Thành, Phùng Minh Thuận. Nhóm tự điền cột "Thành viên".

Lịch theo sprint hằng tuần (thứ Hai đến Chủ nhật). Hạn nộp 23h59 ngày 15/02/2027, nên sau tuần 4 còn thời gian dự phòng để sửa và tập thuyết trình.

## Tuần 1 (14/12 đến 20/12): dựng khung, chạy được, hiểu giao thức

| Vai trò | Việc | Kiểm thử / đầu ra |
|---------|------|-------------------|
| Cả nhóm | [ ] Commit bộ khung theo `HUONG_DAN_COMMIT.md` (mỗi người phần của mình) | `pytest` xanh trên CI |
| Cả nhóm | [ ] Cài đặt theo README, chạy máy chủ mẫu + `python -m loadfuzz fuzz` trên máy mình | Ảnh chụp kết quả fuzz v0 và v1 |
| Cả nhóm | [ ] Đọc SPEC/PROTOCOL, trả lời 7 câu hỏi ở SPEC mục 7, sửa SPEC cho khớp | PR cập nhật `docs/SPEC.md` |
| R1 | [ ] Giải thích được `read_frame`, `decode_body`, chế độ `strict`; viết thêm test khung bị cắt nhỏ tùy ý | `tests/test_protocol.py` |
| R2 | [ ] Chạy `load` 50 client và `ramp 50,100,200` trên máy mình, lưu `results/` | Bảng số liệu v1 |
| R3 | [ ] Tạo khóa API, đặt vào `.env`, chạy `python -m loadfuzz gen` với LLM thật; ghi số token | Bảng chi phí token (mục 5 báo cáo) |
| R4 | [ ] Lập bảng ca kiểm thử từ `mutators.py` (tên, nhóm, kỳ vọng, kết quả v0/v1) | Bảng ca kiểm thử v1 (mục 7) |
| R4 | [ ] Gom nhật ký AI của cả nhóm thành `AI_LOG_B16_Nhom8.xlsx` | File trên Drive `03_AI_Log/` |

## Tuần 2 (21/12 đến 27/12): hoàn thiện chức năng

| Vai trò | Việc | Kiểm thử / đầu ra |
|---------|------|-------------------|
| R1 | [ ] Thêm lỗi cài sẵn thứ 7 ở v0 (ví dụ không giới hạn hàng đợi gửi) và bản sửa ở v1 | Ca fuzz mới phát hiện được, test v0/v1 |
| R1 | [ ] Thêm ca fuzz cho kênh UDP (gói sai độ dài, sai magic, flood) và kiểm tra máy chủ không trả lời gói rác | `tests/test_target.py` |
| R2 | [ ] Giao diện web tối giản cho dashboard (HTML + JS): đăng nhập, chọn kiểu đợt, xem tiến độ qua WSS | Demo trên trình duyệt |
| R2 | [ ] `ramp` ghi thêm CPU/RAM của máy chủ mẫu theo từng bước (psutil) | Biểu đồ kết nối – CPU |
| R3 | [ ] Bộ ≥ 10 ca prompt injection đặt trong đặc tả (tiếng Việt và tiếng Anh) chạy với LLM thật; ghi kết quả | Bảng kết quả mục 6 báo cáo |
| R3 | [ ] Rà soát bảo mật: không log mật khẩu/token, `.env` không bị commit, giới hạn dashboard chỉ chạy trên `127.0.0.1` hoặc mạng lab | Checklist bảo mật |
| R4 | [ ] Chạy AI sinh ca, chọn ca hay đưa vào `mutators.py`, ghi lỗi thật tìm được (nếu có) | SPEC mục 4 cập nhật |

## Tuần 3 (28/12 đến 03/01): đo kiểm, Wireshark, độ bền

| Vai trò | Việc | Kiểm thử / đầu ra |
|---------|------|-------------------|
| R1 | [ ] Thử chạy máy chủ mẫu và công cụ trên hai máy trong LAN (tạo chứng chỉ `--ip`) | Ghi chú cấu hình |
| R2 | [ ] Đo `ramp` 50 → 2000 kết nối (3 lần mỗi mức), tìm nút thắt (băm PBKDF2, file descriptor, CPU) | Biểu đồ + bảng (mục 7) |
| R2 | [ ] Đo độ trễ phát tán ở 50, 100, 200, 500 client; UDP 50 client ở 3 tốc độ gửi | Biểu đồ p50/p95/p99, tỷ lệ mất gói |
| R3 | [ ] Ảnh Wireshark: bắt tay TLS 1.3, khung sai định dạng (giải mã bằng `SSLKEYLOGFILE`), gói UDP 24 byte | 3 ảnh cho mục 4 báo cáo |
| R4 | [ ] So sánh thời gian chạy fuzz tuần tự với số ca; độ ổn định (chạy 5 lần cùng kết quả) | Bảng mục 7 |

## Tuần 4 (04/01 đến 10/01): báo cáo, slide, đóng gói

| Vai trò | Việc | Kiểm thử / đầu ra |
|---------|------|-------------------|
| R4 | [ ] Báo cáo `BCKT_B16_Nhom8.docx` đủ 10 mục (trọng tâm ở mục 4, 5, 7) | File Word |
| R1, R2 | [ ] Mục 3, 4, 7 báo cáo: kiến trúc, giao thức, số liệu | Nội dung báo cáo |
| R3 | [ ] Mục 5, 6, 8 báo cáo: AI, bảo mật, lỗi trong mã do AI sinh mà nhóm phát hiện | Nội dung báo cáo |
| Cả nhóm | [ ] Slide `SLIDE_B16_Nhom8.pptx` 10–15 phút, tập demo: fuzz v0 tìm lỗi → sửa → v1 sạch | File PowerPoint |
| Cả nhóm | [ ] Kiểm tra trước khi nộp (docs/README.md), zip mã nguồn trùng commit cuối | Drive `B16_Nhom8/` |
