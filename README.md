# Hướng dẫn commit bộ khung B16 vào repo mới (nhóm 8)

Thư mục `B16` này chứa đầy đủ bộ khung của đề B16, giữ đúng cấu trúc repo.
Claude **không** push gì. Nhóm tự chép từng phần vào repo, tự commit và mở PR, để lịch sử GitHub đứng tên từng thành viên
(giảng viên yêu cầu **mọi thành viên có commit**).

> File này chỉ để hướng dẫn, **không cần commit** nó vào repo.
> Nhớ ghi nhật ký AI sau mỗi buổi (xem `CONTRIBUTING.md`, mục "Nhật ký AI").
> Repo cũ `LTM` (đề A05) giữ nguyên làm tham khảo, **không** chép code A05 sang repo mới.

## 1. Mỗi file làm gì

### Nền tảng (cấu hình, tài liệu)

| File | Làm gì |
|------|--------|
| `README.md` | Giới thiệu đề B16, cài đặt, chạy demo, test, thành viên, thông tin nộp bài |
| `.gitignore` | Không cho commit `.env`, `certs/`, `data/users.json`, `results/`, `.venv/`, nhật ký AI cá nhân… |
| `.env.example` | Mẫu biến môi trường. Copy thành `.env` trên máy mình, **không commit `.env`** |
| `requirements.txt` / `requirements-dev.txt` | Thư viện chạy / thư viện chạy + test |
| `pyproject.toml` | Cấu hình pytest (cho phép `import common`, `target`… từ thư mục gốc) |
| `data/.gitkeep` | Giữ thư mục `data/` (nơi sinh ra `users.json`) |
| `.editorconfig`, `.gitattributes` | Thống nhất định dạng file, xuống dòng giữa Windows và macOS |
| `CONTRIBUTING.md`, `development.md` | Quy tắc nhóm (nhánh, PR, Tle review), ghi chú khi phát triển |
| `.github/workflows/ci.yml` | CI job `build`: cài Python, chặn commit khóa API, chạy `pytest` |
| `.github/pull_request_template.md`, `.github/ISSUE_TEMPLATE/`, `.github/dependabot.yml` | Mẫu PR, mẫu báo lỗi, tự cập nhật action và thư viện |
| `.github/CODEOWNERS` | Tự động thêm Tle làm Reviewer cho mọi PR |
| `docs/SPEC.md` | 5 chức năng có tiêu chí đo được, lỗi cài sẵn v0/v1, 7 câu hỏi cần chốt |
| `docs/PROTOCOL.md` | Đặc tả giao thức (AI đọc file này để sinh ca), kênh UDP, cách phân loại phản ứng, API dashboard |
| `docs/TASKS.md` | Kế hoạch 4 tuần cho 4 vai trò |
| `docs/README.md`, `docs/README_DRIVE_TEMPLATE.txt` | Đối chiếu 10 mục báo cáo, 5 thành phần nộp; mẫu `README.txt` cho Drive |

### Mã nguồn

| File | Làm gì |
|------|--------|
| `main.py` | **File chính.** `python main.py target [--mode v0]` chạy máy chủ mẫu; `python main.py dashboard` chạy dashboard |
| `common/protocol.py` | Giao thức tự thiết kế: khung = 4 byte độ dài + JSON, loại thông điệp, mã lỗi, `read_frame`, chế độ `strict` |
| `common/tls.py` | Kết nối TLS bắt buộc phiên bản 1.3 cho máy chủ và client |
| `target/config.py` | Cấu hình máy chủ mẫu từ biến môi trường, chọn bản `v0`/`v1` |
| `target/auth.py` | Băm mật khẩu PBKDF2, khóa tạm khi sai 5 lần, cấp token (dùng cả cho dashboard) |
| `target/chat.py` | Lõi chat của máy chủ mẫu: phiên, phòng, phát tán tin, giới hạn tốc độ |
| `target/tcp_server.py` | Nhận kết nối TCP/TLS, đọc khung, timeout, giới hạn số kết nối; v0 cố tình thiếu bảo vệ |
| `target/udp_probe.py` | Dịch vụ UDP phản hồi gói đo 24 byte (RTT, mất gói) |
| `client/connection.py`, `client/cli.py` | Thư viện client đúng giao thức; client dòng lệnh để thử tay |
| `loadfuzz/load.py` | Sinh tải chat 50+ client, đo độ trễ; `run_ramp` tìm số kết nối tối đa |
| `loadfuzz/udp_load.py` | Sinh tải UDP, đo RTT, mất gói, trùng, sai thứ tự |
| `loadfuzz/stats.py` | Phân vị p50/p95/p99 |
| `loadfuzz/mutators.py` | 27 ca fuzzing có sẵn (định khung, JSON, lược đồ, xác thực, ngữ nghĩa, tài nguyên, vận chuyển) |
| `loadfuzz/fuzz.py` | Chạy ca, phân loại `error/reply/dropped/hang/crash`, kiểm tra máy chủ còn sống sau mỗi ca |
| `loadfuzz/__main__.py` | Dòng lệnh `python -m loadfuzz load|ramp|udp|fuzz|gen` |
| `loadfuzz/ai/provider.py` | Gọi LLM, khóa đọc từ `ANTHROPIC_API_KEY` |
| `loadfuzz/ai/casegen.py` | AI sinh ca từ `docs/PROTOCOL.md`, kiểm tra lược đồ chặt, bộ sinh dự phòng khi AI lỗi |
| `loadfuzz/ai/guard.py` | Chống prompt injection trong đặc tả, che khóa ở đầu ra |
| `dashboard/app.py` | FastAPI: đăng nhập, chạy đợt đo/fuzz (REST), đẩy tiến độ (WebSocket) |
| `scripts/gen_cert.py`, `scripts/seed_users.py` | Tạo chứng chỉ tự ký; tạo tài khoản mô phỏng |
| `tests/*.py` | 56 test: giao thức, xác thực, máy chủ mẫu, tải, fuzz v0/v1, AI, dashboard |
| `*/__init__.py` | Đánh dấu thư mục là package Python |

## 2. Ai commit file nào, theo thứ tự nào

Làm **đúng thứ tự**, mỗi bước là một nhánh và một PR, merge xong mới sang bước sau (bước sau `import` code bước trước).
Bước 1 do Tle đẩy thẳng lên `main` **trước khi bật Ruleset**, hoặc tạm tắt Ruleset (xem `HUONG_DAN_CAU_HINH_REPO.md`).
Từ bước 2 trở đi đi qua PR, thêm `youngtlee123` làm Reviewer, Tle Approve rồi mới merge.
Mỗi bước đã được kiểm tra: chép đúng các file đến bước đó thì `pytest` đều xanh.

| Bước | Ai | Nhánh gợi ý | File | Commit message gợi ý |
|------|----|-------------|------|----------------------|
| 1 | Tle (nhóm trưởng) | `main` (ngay sau commit README tạo repo) | `README.md`, `.gitignore`, `.env.example`, `requirements.txt`, `requirements-dev.txt`, `pyproject.toml`, `data/.gitkeep`, `.editorconfig`, `.gitattributes`, `CONTRIBUTING.md`, `development.md`, toàn bộ `.github/`, toàn bộ `docs/` | `Add project setup, docs and CI for B16` |
| 2 | R1 Giao thức | `feature/protocol-framing` | `common/__init__.py`, `common/protocol.py`, `common/tls.py`, `tests/conftest.py`, `tests/test_protocol.py` | `Add length-prefixed JSON protocol with strict and lax modes` |
| 3 | R3 AI và bảo mật | `feature/auth-and-certs` | `target/__init__.py`, `target/config.py`, `target/auth.py`, `scripts/__init__.py`, `scripts/gen_cert.py`, `scripts/seed_users.py`, `tests/test_auth.py` | `Add PBKDF2 login, target config and lab certificates` |
| 4 | R4 Fuzz và báo cáo | `feature/protocol-client` | `client/__init__.py`, `client/connection.py`, `client/cli.py` | `Add protocol client library and CLI` |
| 5 | R1 Giao thức | `feature/sample-server` | `target/chat.py`, `target/tcp_server.py`, `target/udp_probe.py`, `main.py`, `tests/test_target.py` | `Add sample TLS chat server with v0 planted bugs and UDP probe` |
| 6 | R2 Tải và dashboard | `feature/load-generator` | `loadfuzz/__init__.py`, `loadfuzz/stats.py`, `loadfuzz/load.py`, `loadfuzz/udp_load.py`, `loadfuzz/__main__.py`, `tests/test_load.py` | `Add async TCP/UDP load generator and connection ramp` |
| 7 | R4 Fuzz và báo cáo | `feature/fuzz-runner` | `loadfuzz/mutators.py`, `loadfuzz/fuzz.py`, `tests/test_fuzz.py` | `Add fuzz cases and runner that classifies server reactions` |
| 8 | R3 AI và bảo mật | `feature/ai-case-generator` | `loadfuzz/ai/__init__.py`, `loadfuzz/ai/provider.py`, `loadfuzz/ai/casegen.py`, `loadfuzz/ai/guard.py`, `tests/test_casegen.py` | `Add AI test case generation with schema checks and fallback` |
| 9 | R2 Tải và dashboard | `feature/dashboard` | `dashboard/__init__.py`, `dashboard/app.py`, `tests/test_dashboard.py` | `Add REST and WebSocket dashboard for test runs` |

Kiểm tra nhanh sau mỗi bước (trong thư mục repo, đã kích hoạt `.venv`):

| Sau bước | Lệnh kiểm tra | Kết quả |
|----------|---------------|---------|
| 1 | CI trên GitHub | `build` xanh (chưa có test nào) |
| 2 | `pytest` | 13 passed |
| 3 | `pytest` | 17 passed |
| 4 | `python -c "import client"` và `pytest` | không lỗi, 17 passed |
| 5 | `pytest`; `python scripts/gen_cert.py`, `python scripts/seed_users.py alice bob`, `python main.py target` khởi động không lỗi | 25 passed |
| 6 | `pytest`; `python -m loadfuzz load --clients 50` khi máy chủ mẫu đang chạy | 29 passed |
| 7 | `pytest`; `python main.py target --mode v0` rồi `python -m loadfuzz fuzz` thấy lỗi | 32 passed |
| 8 | `pytest`; `python -m loadfuzz gen` (không có khóa thì ra ca `spec-fallback`) | 52 passed |
| 9 | `pytest`; `python main.py dashboard` rồi mở `https://127.0.0.1:8443/docs` | 56 passed |

Mỗi người nên **đọc kỹ file mình commit** và giải thích được nó. Muốn nhiều commit hơn thì commit từng file một trong cùng nhánh.

## 3. Lệnh git cho mỗi bước

Ví dụ bước 2 (R1), Windows PowerShell. Giả sử repo đã clone ở `G:\Nhom\LTM--Group-8` và thư mục bộ khung giải nén ở `G:\Nhom\B16`.

```powershell
# 1. Cập nhật main mới nhất
cd G:\Nhom\LTM--Group-8
git checkout main
git pull

# 2. Tạo nhánh cho việc của mình
git checkout -b feature/protocol-framing

# 3. Chép đúng các file của bước mình (giữ nguyên đường dẫn)
New-Item -ItemType Directory -Force common, tests | Out-Null
Copy-Item ..\B16\common\__init__.py, ..\B16\common\protocol.py, ..\B16\common\tls.py common\
Copy-Item ..\B16\tests\conftest.py, ..\B16\tests\test_protocol.py tests\

# 4. Chạy thử trước khi commit
pytest

# 5. Commit và push
git add common tests
git status        # kiểm tra KHÔNG có .env, certs/, data/users.json
git commit -m "Add length-prefixed JSON protocol with strict and lax modes"
git push -u origin feature/protocol-framing
```

macOS/Linux: thay `Copy-Item` bằng `cp`, `New-Item` bằng `mkdir -p`.

Sau đó trên GitHub bấm **Compare & pull request**, điền mẫu PR, mục **Reviewers** chọn `youngtlee123`.
Chờ CI `build` xanh **và Tle Approve**, Tle bấm **Merge pull request** (*Create a merge commit*) rồi **Delete branch**. Kiểu merge này giữ nguyên từng commit đứng tên bạn trên `main`.
Báo cả nhóm để người làm bước tiếp theo `git pull` lại `main`.

Lưu ý:
- Đặt `git config --global user.name` và `user.email` trùng tài khoản GitHub trước commit đầu tiên, để commit hiện đúng người.
- `main` thay đổi trong lúc làm: `git fetch` rồi `git merge origin/main`, hoặc bấm **Update branch** trên PR.
- Không bao giờ commit `.env`, khóa API hay mật khẩu. CI chặn file `.env` và chuỗi giống khóa API.

## 4. Sau khi đủ 9 bước

1. Mỗi người chạy lại từ đầu theo README trên máy mình (kể cả demo fuzz v0 → v1).
2. Cả nhóm trả lời 7 câu hỏi ở `docs/SPEC.md` mục 7, chia vai trò R1–R4, rồi theo `docs/TASKS.md`.
3. Mỗi người tự điền dòng của mình trong bảng thành viên ở `README.md` (một PR nhỏ, thêm một commit cho mỗi người).
