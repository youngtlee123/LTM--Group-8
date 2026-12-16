# Hướng dẫn phát triển

Cài đặt và chạy lần đầu: xem [README](README.md#cài-đặt-trên-máy-mới). Quy trình nhánh/PR: xem [CONTRIBUTING](CONTRIBUTING.md).
File này ghi các quy ước khi sửa code.

## Thêm một ca fuzzing

1. Thêm một `FuzzCase(...)` vào `builtin_cases()` trong `loadfuzz/mutators.py`: tên duy nhất, mô tả, nhóm,
   các đoạn byte (`frame_json`, `frame_bytes` hoặc byte tự ghép), kỳ vọng (`expect_codes`, `expect_types`, `expect_close`).
2. Chạy `pytest tests/test_fuzz.py -q`: bản v1 phải qua ca mới. Nếu không qua mà kỳ vọng đúng, đó là **lỗi thật**:
   ghi vào SPEC mục 4 và sửa trong `target/` bằng một PR `fix/...`.
3. Nếu ca mới nhắm lỗi cài sẵn ở v0, thêm kiểm tra vào `test_buggy_server_v0_bugs_are_found`.

## Thêm một loại thông điệp vào máy chủ mẫu

1. Thêm hằng số vào `T` trong `common/protocol.py`.
2. Xử lý trong `ChatService.handle` (`target/chat.py`), trả lời bằng `make(...)` với cùng `id`, lỗi bằng `ProtocolError`.
3. Thêm hàm tiện dụng trong `client/connection.py` nếu cần.
4. Viết test trong `tests/test_target.py`.
5. Cập nhật bảng trong `docs/PROTOCOL.md` (AI đọc tệp này để sinh ca, nên phải luôn đúng).

## Biến môi trường

Xem `.env.example`. Mọi khóa bí mật (khóa API, mật khẩu mô phỏng) chỉ nằm trong `.env` trên máy mình
hoặc trong GitHub Secrets nếu CI cần.

## Mẹo

- Log chi tiết: `python main.py --log-level DEBUG target`.
- Chạy một test: `pytest tests/test_fuzz.py -k v0 -q`.
- Xem ca AI đề xuất mà chưa chạy: `python -m loadfuzz gen --n 10`.
- Demo hai máy: `python scripts/gen_cert.py --ip <IP máy chủ>`, đặt `TARGET_HOST=0.0.0.0` trên máy chạy máy chủ mẫu,
  máy sinh tải dùng `--host <IP> --server-name <IP>` và chép `certs/server.crt` sang. Chỉ làm trong mạng lab của nhóm.
