# PROTOCOL: Giao thức của máy chủ mẫu B16 (TCP + TLS 1.3 và UDP)

Đề B16 kiểm thử **một giao thức tự thiết kế**. Nhóm dùng giao thức chat nhiều phòng dưới đây làm
"máy chủ mẫu" (`target/`). Bộ công cụ `loadfuzz/` vừa nói đúng giao thức này để sinh tải, vừa cố tình
nói sai để tìm lỗi. Tài liệu này cũng là **đầu vào cho AI sinh ca kiểm thử** (`loadfuzz/ai/generator.py`),
nên hãy giữ bảng thông điệp và mã lỗi luôn đúng với mã nguồn.

Mã nguồn: [`common/protocol.py`](../common/protocol.py). Phiên bản giao thức: `v = 1`.

## 1. Tầng vận chuyển

- Kênh chính: TCP, cổng mặc định **9443**, bọc **TLS 1.3** (server và client đều đặt `minimum_version = TLSv1_3`).
- Server xác thực bằng chứng chỉ (tự ký trong lab, tạo bằng `scripts/gen_cert.py`). Client kiểm tra chứng chỉ và hostname.
- Người dùng xác thực ở tầng ứng dụng bằng lệnh `AUTH` (tên + mật khẩu) bên trong kênh TLS.
- Kênh phụ: UDP cổng **9444**, gói nhị phân cố định 24 byte để đo RTT, mất gói, trùng, sai thứ tự (mục 6).
- Máy chủ phục vụ tối đa `MAX_CONNECTIONS` kết nối TCP (mặc định 2000); quá thì trả `ERROR 503` và đóng.

## 2. Định khung thông điệp

```
 0               1               2               3
+---------------+---------------+---------------+---------------+
|                 Length (uint32, big-endian)                   |
+---------------------------------------------------------------+
|              Body: JSON UTF-8, đúng Length byte ...           |
+---------------------------------------------------------------+
```

- `Length` = số byte của phần thân, từ 1 đến 65.536 (64 KiB).
- `Length = 0` hoặc lớn hơn 64 KiB: server trả `ERROR 413` rồi **đóng kết nối** (không còn xác định được ranh giới khung).
- Thân JSON sai cú pháp: server trả `ERROR 400` và **giữ kết nối** (ranh giới khung vẫn đúng).
- Lý do chọn tiền tố độ dài thay vì ký tự phân cách: không cần escape nội dung, đọc đúng một lần `readexactly`, chặn được khung quá lớn trước khi cấp bộ nhớ.

Phần thân luôn có dạng:

```json
{"v": 1, "type": "SEND", "id": 7, "data": {"room": "dev", "text": "Xin chào", "client_ts": 1765790000123.4}}
```

| Trường | Bắt buộc | Ý nghĩa |
|--------|----------|---------|
| `v` | không (mặc định 1) | Phiên bản giao thức |
| `type` | có | Loại thông điệp (bảng dưới) |
| `id` | với yêu cầu | Số nguyên do client tự tăng; trả lời mang cùng `id` để client ghép cặp |
| `data` | không (mặc định `{}`) | Tham số |


## 3. Các loại thông điệp

### Client → Server (yêu cầu, có `id`)

| type | data | Trả lời thành công |
|------|------|--------------------|
| `AUTH` | `username`, `password` | `AUTH_OK {username, token, rooms}` |
| `JOIN` | `room` (`[a-z0-9_-]{1,32}`) | `JOINED {room, members, history}` + `PRESENCE join` tới người khác |
| `LEAVE` | `room` | `LEFT {room}` + `PRESENCE leave` |
| `SEND` | `room`, `text` (≤ 2000 ký tự), `client_ts` (ms) | `ACK {room, msg_id, server_ts}` + `MSG` tới mọi thành viên |
| `LIST_ROOMS` | | `ROOMS {rooms: [{name, members}]}` |
| `HISTORY` | `room`, `limit` (≤ 200) | `HISTORY_RESULT {room, messages}`; bỏ bớt tin cũ nhất để vừa một khung 64 KiB (`JOINED` cũng vậy) |
| `PING` | | `PONG {server_ts}` |

### Server → Client (sự kiện, không có `id`)

| type | data |
|------|------|
| `MSG` | `room`, `msg_id`, `from`, `text`, `client_ts`, `server_ts` |
| `PRESENCE` | `room`, `user`, `event` (`join`/`leave`) |
| `ERROR` | `code`, `message` (không có `id` khi lỗi không gắn với yêu cầu nào, ví dụ timeout) |

`client_ts` và `server_ts` dùng để đo độ trễ phát tán khi chạy tải (`python -m loadfuzz load`). `PING` được phép gửi trước `AUTH` (dùng để kiểm tra máy chủ còn sống).

## 4. Mã lỗi

| code | Tên | Khi nào | Kết nối |
|------|-----|---------|---------|
| 400 | BAD_REQUEST | JSON sai, lồng quá sâu, số quá dài, ký tự Unicode hỏng, thiếu trường, sai kiểu `data`/`id`, tên phòng sai, loại lệnh lạ | giữ |
| 401 | UNAUTHENTICATED | Gửi lệnh khác trước `AUTH` | giữ |
| 403 | AUTH_FAILED | Sai tên hoặc mật khẩu (không nói rõ sai cái nào) | giữ |
| 404 | NOT_FOUND | Phòng không tồn tại | giữ |
| 408 | TIMEOUT | Không `AUTH` trong 10 s, hoặc không có khung nào trong 90 s | **đóng** |
| 409 | NOT_IN_ROOM | Gửi tin / xem lịch sử ở phòng chưa tham gia | giữ |
| 413 | FRAME_TOO_LARGE | Khung rỗng hoặc > 64 KiB | **đóng** |
| 423 | LOCKED | Sai mật khẩu 5 lần trong 60 s | giữ |
| 429 | RATE_LIMITED | Gửi quá 10 tin/s (cho phép dồn 20) | giữ |
| 500 | INTERNAL | Lỗi không lường trước (bản v1 bắt lại, ghi log, không rơi kết nối) | giữ |
| 503 | SERVER_BUSY | Quá `MAX_CONNECTIONS` kết nối | **đóng** |

## 5. Timeout và thử lại

| Tham số | Giá trị | Biến môi trường |
|---------|---------|-----------------|
| Bắt tay TLS | 10 s | |
| Chờ `AUTH` sau khi kết nối | 10 s | `AUTH_TIMEOUT` |
| Không hoạt động | 90 s (client nên `PING` mỗi 30 s) | `IDLE_TIMEOUT` |
| Chờ trả lời một yêu cầu (phía client) | 30 s | |
| Công cụ fuzz chờ phản ứng mỗi ca | 3 s (ca chờ hết hạn `AUTH`: `AUTH_TIMEOUT` + 3 s) | |
| AI sinh ca kiểm thử | 60 s, quá hạn thì dùng bộ sinh dự phòng | `AI_TIMEOUT` |
| Hàng đợi gửi mỗi client | 256 tin, đầy thì ngắt client chậm | |

Thử lại:

- Client **không** tự kết nối lại: mất kết nối thì mọi yêu cầu đang chờ báo lỗi và người dùng mở lại phiên. Công cụ đo cũng không thử lại, để mỗi lỗi được đếm đúng một lần. Tự kết nối lại là hướng phát triển.
- `SEND` chưa có `ACK` thì không tự gửi lại, tránh trùng tin.
- Gọi AI gặp HTTP 429 hoặc 503 thì thử lại đúng một lần bằng `AI_FALLBACK_MODEL`; vẫn lỗi thì dùng bộ ca dự phòng.

## 6. Kênh UDP đo chất lượng (probe)

Mã nguồn: [`target/udp_probe.py`](../target/udp_probe.py), công cụ đo: [`loadfuzz/udp_load.py`](../loadfuzz/udp_load.py).

```
 0       2   3   4               8               12                      20      24
+-------+---+---+---------------+---------------+-----------------------+-------+
| magic |ver|flg|   client_id   |      seq      |  client_ts_us (uint64)|  pad  |
| 0xB16B| 1 |   |   (uint32)    |   (uint32)    |                       |  4 B  |
+-------+---+---+---------------+---------------+-----------------------+-------+
```

- Client gửi với `flags = 0`; máy chủ trả lại nguyên gói với `flags = 0x01` (ECHO).
- Gói sai độ dài, sai `magic`/`ver`, hoặc đã có cờ ECHO: **bỏ, không trả lời** (tránh bị dùng để khuếch đại hoặc tạo vòng lặp), đếm vào `malformed`.
- Client tự tính: RTT = thời điểm nhận − `client_ts_us`; mất gói = `seq` không quay về; trùng = `seq` nhận hai lần; sai thứ tự = `seq` nhỏ hơn `seq` lớn nhất đã nhận.
- Fuzz kênh UDP: `python -m loadfuzz udp-fuzz` ([`loadfuzz/udp_fuzz.py`](../loadfuzz/udp_fuzz.py)), 16 ca: sai độ dài, sai định dạng, cờ ECHO (vòng lặp), gói 65 000 byte, 2000 gói rác dồn dập. Kỳ vọng: không trả lời gói sai và vẫn ECHO gói đúng ngay sau mỗi ca.
- UDP không bọc TLS: gói chỉ chứa số thứ tự và thời điểm, không có dữ liệu bí mật (ghi rõ trong mục 6 báo cáo; DTLS là hướng phát triển).

## 7. Cách công cụ phân loại phản ứng khi fuzzing

Mã nguồn: [`loadfuzz/fuzz.py`](../loadfuzz/fuzz.py) (danh sách ca ở `build_cases()`).

| Phản ứng | Nghĩa | Đánh giá |
|----------|-------|----------|
| `ERROR <mã>` | Máy chủ trả `ERROR` có mã | Đúng nếu mã nằm trong kỳ vọng của ca |
| `trả <loại>` | Máy chủ trả thông điệp thường | Đúng nếu khớp loại kỳ vọng |
| `+ đóng` | Máy chủ chủ động đóng sau khi trả lời | Bắt buộc với 408, 413, 503 |
| `đóng` | Đóng kết nối mà **không** trả lời gì | Lỗi mức 3: client không biết vì sao |
| `không báo lỗi/treo` | Không trả lời, không đóng trong thời gian chờ | Lỗi mức 3: giữ tài nguyên vô hạn |
| `máy chủ không phản hồi` | Sau ca, kết nối mới + `PING` không có `PONG` | Lỗi mức 4: sập máy chủ |

Sau **mỗi** ca công cụ mở kết nối mới gửi `PING` để biết ca nào làm hỏng máy chủ.

## 8. Luồng chính (sơ đồ tuần tự)

```mermaid
sequenceDiagram
    participant U as Người dùng (trình duyệt / curl)
    participant D as Dashboard (REST + WSS)
    participant L as LLM
    participant F as loadfuzz
    participant T as Máy chủ mẫu (TCP/TLS)
    U->>D: POST /api/login -> token
    U->>D: POST /api/runs {kind: fuzz, use_ai: true}
    D->>L: đặc tả PROTOCOL.md trong <spec> (chỉ là dữ liệu)
    L-->>D: JSON các ca kiểm thử (hoặc lỗi/timeout -> bộ sinh dự phòng)
    D->>D: kiểm tra lược đồ chặt, loại ca sai
    U->>D: WSS /ws/runs/{id}, khung đầu {token}
    loop từng ca
        D->>F: chạy ca
        F->>T: TLS 1.3 + byte sai định dạng
        T-->>F: ERROR / trả lời / đóng / im lặng
        F->>T: kết nối mới + PING (máy chủ còn sống?)
        D-->>U: sự kiện tiến độ {case, passed, reaction}
    end
    D-->>U: {type: done, result: findings}
```

## 9. API của dashboard (REST + WebSocket)

Mã nguồn: [`dashboard/app.py`](../dashboard/app.py). Chạy trên HTTPS/WSS cổng 8443, tài liệu tự sinh ở `/docs`.

| Phương thức | Đường dẫn | Ghi chú |
|-------------|-----------|---------|
| POST | `/api/login` | `{username, password}` → `{token}` (dùng tài khoản mô phỏng) |
| GET | `/api/health` | Máy chủ mẫu còn sống không, AI ở chế độ `llm` hay `fallback-only` |
| POST | `/api/runs` | `{kind: load\|ramp\|udp\|fuzz, clients, rooms, messages, interval, steps, packets, use_ai}` → 202 `{id}`; 409 nếu đang có đợt khác chạy |
| GET | `/api/runs`, `/api/runs/{id}` | Danh sách, chi tiết (sự kiện, kết quả) |
| WS | `/ws/runs/{id}` | Khung đầu client gửi `{"token": "..."}` (không để token trên URL); máy chủ đẩy sự kiện `progress`, `sample` (load/udp, mỗi 0,5 s), `step` (ramp), `case` (fuzz), kết thúc bằng `{"type":"done"}`. Token sai: đóng mã 4401; không có đợt: 4404 |
| POST | `/api/runs/{id}/cancel` | Hủy đợt đang chạy (chỉ người tạo): 403 người khác, 409 đã kết thúc. Mỗi đợt tối đa 5 phút; trạng thái `done`, `error`, `cancelled`, `timeout` |
| GET | `/` | Giao diện web (đăng nhập, tạo đợt, biểu đồ trực tiếp) |

Dashboard **không nhận địa chỉ đích từ người dùng**: chỉ bắn vào `TARGET_HOST:TARGET_TCP_PORT` trong `.env`.

## 10. Chụp Wireshark cho báo cáo

1. Chạy máy chủ mẫu và Wireshark, lọc `tcp.port == 9443`. Ảnh 1: bắt tay TLS 1.3 (ClientHello, ServerHello, `Application Data`), thấy nội dung bị mã hóa.
2. Để minh họa định khung và các khung sai do fuzzing gửi, chạy công cụ với `SSLKEYLOGFILE=captures/sslkeys.log`, trong Wireshark vào
   *Preferences > Protocols > TLS > (Pre)-Master-Secret log filename* trỏ tới file đó. Ảnh 2: phần giải mã thấy 4 byte độ dài + JSON.
3. Ảnh 3: lọc `udp.port == 9444` khi chạy `python -m loadfuzz udp`, thấy gói 24 byte và gói ECHO.
4. Chỉ làm trong lab, xóa file khóa sau khi chụp; không commit (đã có trong `.gitignore`).
