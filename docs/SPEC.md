# SPEC: B16 Bộ kiểm thử tải và fuzzing cho giao thức tự thiết kế

> Bản nháp đầu do trợ lý AI soạn theo "Prompt khởi động" của giảng viên. Nhóm 8 cần đọc lại,
> trả lời các câu hỏi ở mục 7 và sửa số liệu mục tiêu cho khớp với kết quả đo thật.

## 1. Bài toán và người dùng

| Mục | Nội dung (theo bảng đề tài) |
|-----|------------------------------|
| Giải quyết việc gì, cho ai | **Tìm lỗi giao thức trước khi đưa vào dùng**; người dùng là **đội phát triển** |
| Kỹ thuật mạng | **Client bất đồng bộ** sinh **hàng nghìn kết nối TCP/UDP**, gửi **thông điệp sai định dạng** |
| Vai trò của AI | **Sinh ca kiểm thử từ tài liệu đặc tả giao thức** |
| Trọng tâm báo cáo | **Số kết nối tối đa, độ trễ theo tải; danh sách lỗi tìm được và cách sửa trong máy chủ mẫu** |

Hệ thống gồm hai phần:

- **Máy chủ mẫu** (`target/`): chat nhiều phòng trên TCP + TLS 1.3 với giao thức nhóm tự thiết kế (4 byte độ dài + JSON), và dịch vụ UDP đo RTT. Có hai bản: **v0** cài sẵn lỗi điển hình (để công cụ tìm ra), **v1** là bản đã sửa.
- **Bộ công cụ** (`loadfuzz/` + `dashboard/`): sinh tải đúng giao thức, fuzzing sai giao thức, AI sinh ca từ `docs/PROTOCOL.md`, dashboard REST + WebSocket để chạy và xem tiến độ.

Dữ liệu: chỉ tài khoản và tin nhắn **mô phỏng**; công cụ chỉ bắn vào máy chủ mẫu **trong mạng lab của nhóm** (yêu cầu chung 6).

## 2. Năm chức năng chính và tiêu chí chấp nhận đo được

| # | Chức năng | Tiêu chí chấp nhận (đo được) | Cách kiểm chứng |
|---|-----------|------------------------------|-----------------|
| F1 | **Sinh tải TCP/TLS đúng giao thức** | Chạy ≥ 50 client đồng thời (bắt buộc), thử 100, 200, 500, 1000; tỷ lệ giao tin 100% ở 50 client; xuất p50/p95/p99 độ trễ phát tán và thời gian bắt tay + đăng nhập ra JSON/CSV | `tests/test_load.py`, `python -m loadfuzz load` |
| F2 | **Tìm số kết nối tối đa** | Chế độ `ramp` tăng dần số kết nối, dừng khi tỷ lệ thành công < 99%; báo cáo được con số tối đa và lý do (giới hạn `MAX_CONNECTIONS`, CPU băm mật khẩu, giới hạn file descriptor) | `tests/test_load.py::test_ramp_finds_connection_limit` |
| F3 | **Fuzzing giao thức** | ≥ 25 ca có sẵn thuộc 7 nhóm (khung, cấu trúc, xác thực, lệnh, tốc độ, tài nguyên, UDP); phân loại đúng phản ứng (PROTOCOL mục 7); trên bản v0 tìm ra **≥ 5 lỗi**, trên bản v1 **0 lỗi** | `tests/test_fuzz.py` |
| F4 | **AI sinh ca kiểm thử từ đặc tả** | AI đề xuất ≤ 30 ca dạng JSON; 100% ca được kiểm tra lược đồ chặt trước khi chạy; AI lỗi, chậm quá 60 s hoặc chưa có khóa thì dùng bộ sinh dự phòng và công cụ vẫn chạy; ghi số token mỗi lần gọi | `tests/test_ai_generator.py` |
| F5 | **Dashboard REST + WebSocket an toàn** | Đăng nhập mới chạy được; tiến độ từng ca đẩy qua WSS; mỗi lúc một đợt (409); không nhận địa chỉ đích từ người dùng; ≥ 10 ca prompt injection trong đặc tả không làm AI sinh ca nhắm máy khác hay lộ khóa (0/10 lọt) | `tests/test_dashboard.py`, `tests/test_ai_prompt_injection.py`, mục 6 báo cáo |

## 3. Yêu cầu phi chức năng

| Yêu cầu | Mục tiêu ban đầu | Ghi chú đo |
|---------|------------------|------------|
| Số client đồng thời | ≥ 50 (bắt buộc); mục tiêu tìm ngưỡng ≥ 500 kết nối TCP/TLS | `python -m loadfuzz ramp --steps 50,100,200,500,1000` |
| Độ trễ phát tán | p50 < 10 ms, p95 < 50 ms ở 50 client (localhost) | Đồng hồ chung khi chạy một máy; nhiều máy thì đồng bộ NTP |
| Tải UDP | 50 client × 200 gói; báo tỷ lệ mất gói, RTT p50/p95, gói trùng, sai thứ tự | `python -m loadfuzz udp` |
| Thời gian một đợt fuzz | < 2 phút cho bộ ca có sẵn | Kết quả lưu `results/` |
| Bền vững | Công cụ không tự làm sập máy đo: mỗi lúc một đợt, giới hạn `MAX_LOAD_CLIENTS` | |
| Bảo mật | TLS 1.3 bắt buộc, đăng nhập, khóa API trong biến môi trường, `.env` trong `.gitignore` | Kiểm tra trước khi nộp |

## 4. Lỗi cài sẵn trong máy chủ mẫu v0 (để có "danh sách lỗi và cách sửa")

| # | Lỗi ở v0 | Ca fuzzing phát hiện | Phản ứng v0 | Cách sửa ở v1 |
|---|----------|----------------------|-------------|---------------|
| L1 | Tin độ dài khai báo, không giới hạn khung | `01_len_over_max`, `02_len_huge` | `hang` (chờ dữ liệu không bao giờ tới) | Kiểm tra `Length ≤ 64 KiB` ngay khi đọc header, trả 413 và đóng |
| L2 | Không có thời gian chờ `AUTH` | `15_silent` | `hang` (slowloris giữ kết nối mãi) | `AUTH_TIMEOUT` 10 s, trả 408 và đóng |
| L3 | Không kiểm tra kiểu `data` | `11_data_string`, `12_data_array` | `dropped` (AttributeError) | Kiểm tra `data` là object, trả 400 |
| L4 | JSON lồng sâu làm `json.loads` ném `RecursionError` | `14_deep_json` | `dropped` | Bắt `RecursionError`, trả 400 (**lỗi thật** tìm ra trong khung A05 cũ) |
| L5 | Không kiểm tra kiểu `id` | `13_id_string` | `wrong_reply` (trả PONG) | Kiểm tra `id` là số nguyên, trả 400 |
| L6 | Lỗi lạ làm rơi kết nối | `11_data_string`, `12_data_array` | `dropped` | Bắt mọi exception, trả 500, ghi log |
| L7 | Không giới hạn tốc độ gửi tin | `L7_rate_limit` (gửi dồn 40 `SEND` liền nhau, không chờ `ACK`) | `wrong_reply` (cả 40 tin đều `ACK` và phát tán cho cả phòng) | Token bucket mỗi kết nối: 10 tin/s, dồn tối đa 20 (`RATE_PER_SEC`, `RATE_BURST`), quá thì trả 429 và giữ kết nối |
| L8 | Thời gian chờ `AUTH` tính lại sau mỗi khung | `16_ping_only` | `hang` (gửi PING đều đặn thì giữ kết nối mãi) | Tính một thời hạn từ lúc mở kết nối, trả 408 và đóng (**lỗi thật**, AI phát hiện khi rà code) |
| L9 | Tên phòng có ký tự xuống dòng ở cuối vẫn được chấp nhận | `23_room_newline` | Trước khi sửa: `wrong_reply` (trả JOINED). Hiện nay: trả 400, vì bản sửa áp dụng cho cả v0 và v1 | Dùng `ROOM_RE.fullmatch`, trả 400 (**lỗi thật**, AI phát hiện khi rà code) |
| L10 | Tin có nửa ký tự Unicode (`"\ud800"`) không mã hóa lại UTF-8 được khi phát tán | `29_lone_surrogate` | Mọi người trong phòng bị ngắt; tin nằm trong lịch sử nên không ai `JOIN` lại được | Thử mã hóa lại trong `decode_body`, hỏng thì trả 400 (**lỗi thật**, có cả ở v1 trước 29/12, AI phát hiện khi rà code) |
| L11 | Lịch sử phòng vượt 64 KiB | `30_history_over_frame` | Không trả `HISTORY_RESULT`; người mới không `JOIN` được phòng có nhiều tin dài | `history()` bỏ bớt tin cũ nhất cho vừa một khung (**lỗi thật**, có cả ở v1 trước 29/12, AI phát hiện khi rà code) |
| L12 | Số nguyên hơn 4300 chữ số làm `json.loads` ném `ValueError` | `28_int_5000_digits` | `đóng`, không trả `ERROR` | Bắt `ValueError`, trả 400 (**lỗi thật**, có cả ở v1 trước 29/12, AI phát hiện khi rà code) |
| L13 | `client_ts` là `NaN` hoặc `Infinity` vẫn được nhận | `31_ts_nan` | Trả `ACK` và phát tán `NaN`, không phải JSON hợp lệ | Kiểm tra số hữu hạn, trả 400 (**lỗi thật**, có cả ở v1 trước 31/12, AI phát hiện khi rà code) |

Nhóm nên **tìm thêm lỗi thật** bằng ca do AI sinh và ghi vào bảng này (mục 7 báo cáo).

## 5. Phạm vi

Có: máy chủ mẫu TCP/TLS + UDP, sinh tải TCP/UDP, tìm số kết nối tối đa, ≥ 25 ca fuzz, AI sinh ca, dashboard REST/WSS, lưu kết quả JSON/CSV.
Không làm (ghi vào hạn chế): fuzzing có phản hồi độ phủ mã (coverage-guided), DTLS cho UDP, kiểm thử giao thức của bên thứ ba, chạy phân tán nhiều máy sinh tải (để hướng phát triển).

## 6. Kiến trúc tóm tắt

Xem sơ đồ trong [README](../README.md#kiến-trúc) và luồng chính trong [PROTOCOL](PROTOCOL.md#8-luồng-chính-sơ-đồ-tuần-tự).
Lý do: client `asyncio` mở hàng nghìn kết nối trong một tiến trình (không cần một thread mỗi kết nối);
TCP + TLS cho kênh lệnh vì cần thứ tự và không mất; UDP cho đo RTT/mất gói vì đó chính là thứ cần quan sát;
REST + WebSocket cho dashboard vì trình duyệt không mở socket TCP thô và cần đẩy tiến độ thời gian thực.

## 7. Câu hỏi nhóm cần chốt (tối đa 7, theo prompt khởi động)

1. (Chưa chốt) Demo trên một máy hay hai máy trong LAN (một máy chạy máy chủ mẫu, một máy sinh tải)? Ảnh hưởng chứng chỉ và cách đo độ trễ.
2. Ngưỡng kết nối muốn chứng minh (500, 1000, 2000)? Trên Windows cần chỉnh giới hạn socket nào? **Kết quả đo 28/12:** ổn định tới 2000 kết nối (Windows 11), 2100 thì trả 503 do `MAX_CONNECTIONS=2000`; không phải chỉnh socket.
3. Dùng dịch vụ AI nào (Claude API, Gemini, mô hình cục bộ qua Ollama)? Ai giữ khóa API, hạn mức chi phí bao nhiêu? **Đã chốt:** Gemini, mỗi người tự lấy khóa trên AI Studio và để trong `.env`.
4. Dashboard có cần giao diện web (HTML + JS) hay chỉ dùng `/docs` của FastAPI và dòng lệnh? **Đã chốt:** có giao diện web.
5. Có cần thêm ca fuzz cho kênh UDP (gói sai độ dài, flood) không? **Đã chốt:** có, 16 ca `udp-fuzz`.
6. Ngoài 6 lỗi cài sẵn, nhóm muốn cài thêm lỗi nào ở v0 (ví dụ rò bộ nhớ khi client chậm)? **Đã chốt:** L7, v0 không giới hạn tốc độ gửi tin (xem mục 4).
7. (Chưa chốt) Có so sánh với công cụ có sẵn (ví dụ `locust`, `boofuzz`) trong báo cáo không?
