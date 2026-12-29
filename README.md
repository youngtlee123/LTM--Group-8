# B16: Bộ kiểm thử tải và fuzzing cho giao thức tự thiết kế

Đồ án nhóm môn **Lập trình mạng** (HK1 2026-2027, lớp 012012301305), **nhóm 8**, 4 người.

| | |
|---|---|
| Mã đề tài | **B16** (Nhóm B: ứng dụng mạng tích hợp AI) |
| Giải quyết việc gì, cho ai | **Tìm lỗi giao thức trước khi đưa vào dùng**, cho **đội phát triển** |
| Kỹ thuật mạng | **Client bất đồng bộ** (`asyncio`) sinh **hàng nghìn kết nối TCP/TLS và UDP**, gửi **thông điệp sai định dạng** |
| Vai trò của AI | **Sinh ca kiểm thử từ tài liệu đặc tả giao thức** (`docs/PROTOCOL.md`) |
| Trọng tâm báo cáo | **Số kết nối tối đa, độ trễ theo tải; danh sách lỗi tìm được và cách sửa trong máy chủ mẫu** |
| Dữ liệu | Chỉ tài khoản và tin nhắn **mô phỏng**; chỉ bắn vào máy chủ mẫu trong **mạng lab** của nhóm |

## Mục lục

1. [Kiến trúc](#kiến-trúc)
2. [Cài đặt trên máy mới](#cài-đặt-trên-máy-mới)
3. [Biến môi trường](#biến-môi-trường)
4. [Chạy demo](#chạy-demo)
5. [Kiểm thử và đo tải](#kiểm-thử-và-đo-tải)
6. [Cấu trúc thư mục](#cấu-trúc-thư-mục)
7. [Đáp ứng yêu cầu của giảng viên](#đáp-ứng-yêu-cầu-của-giảng-viên)
8. [Thành viên và phân công](#thành-viên-và-phân-công)
9. [Thông tin nộp bài](#thông-tin-nộp-bài)

## Kiến trúc

```mermaid
flowchart LR
    USER["Người dùng<br/>trình duyệt / curl / dòng lệnh"] -- "HTTPS + WSS" --> DASH
    CLI["python -m loadfuzz"] --> TOOLS
    subgraph Tool["Bộ công cụ B16"]
        DASH["Dashboard FastAPI<br/>REST + WebSocket<br/>dashboard/app.py"] --> TOOLS
        TOOLS["loadfuzz/<br/>load.py · udp_load.py<br/>udp_fuzz.py · fuzz.py"]
        DASH --> AIGEN["AI sinh ca kiểm thử<br/>+ chống prompt injection<br/>loadfuzz/ai/"]
        AIGEN --> TOOLS
    end
    AIGEN -- "HTTPS, khóa trong biến môi trường" --> LLM["Dịch vụ LLM"]
    AIGEN -. "lỗi / chậm / không có khóa" .-> FB["Bộ sinh dự phòng<br/>từ đặc tả"]
    TOOLS -- "TCP + TLS 1.3<br/>khung 4 byte + JSON<br/>(đúng và SAI định dạng)" --> TCP
    TOOLS -- "UDP 24 byte<br/>seq + timestamp" --> UDP
    subgraph Target["Máy chủ mẫu (python main.py target)"]
        TCP["Kênh TCP/TLS<br/>target/tcp_server.py"] --> CORE["Chat nhiều phòng<br/>target/chat.py"]
        CORE --> AUTH["Xác thực PBKDF2<br/>target/auth.py"]
        UDP["UDP probe<br/>target/udp_probe.py"]
    end
```

Máy chủ mẫu có hai bản: **v0** cài sẵn lỗi điển hình (khung quá lớn, slowloris, sai kiểu dữ liệu, JSON lồng sâu...) để công cụ tìm ra,
và **v1** là bản đã sửa. Demo chính: chạy fuzz lên v0 thấy danh sách lỗi, chạy lại lên v1 thấy sạch (xem [SPEC mục 4](docs/SPEC.md)).

| Thành phần | Công nghệ |
|------------|-----------|
| Ngôn ngữ | Python 3.11 trở lên (`asyncio`, `ssl`) |
| Kênh socket | TCP + TLS 1.3 và UDP, giao thức tự thiết kế ([docs/PROTOCOL.md](docs/PROTOCOL.md)) |
| Dịch vụ hiện đại | FastAPI: REST + WebSocket |
| AI | Google Gemini API (gọi bằng `httpx`), có bộ sinh dự phòng khi không có khóa hoặc AI lỗi |
| Kiểm thử | pytest, chạy tự động trong GitHub Actions (job `build`) |

## Cài đặt trên máy mới

Yêu cầu: **Python 3.11 trở lên** và **Git**. Kiểm tra bằng `python --version` (macOS/Linux có thể là `python3`).

**Bước 1. Lấy mã nguồn** (hoặc giải nén `MANGUON_B16_Nhom8.zip` rồi `cd` vào thư mục):

```bash
git clone https://github.com/youngtlee123/LTM--Group-8.git
cd LTM--Group-8
```

**Bước 2. Tạo môi trường ảo và cài thư viện**

| macOS / Linux | Windows (PowerShell) |
|---------------|----------------------|
| `python3 -m venv .venv` | `python -m venv .venv` |
| `source .venv/bin/activate` | `.venv\Scripts\Activate.ps1` |
| `pip install -r requirements-dev.txt` | `pip install -r requirements-dev.txt` |

**Bước 3. Tạo file `.env`** rồi mở ra điền `DEMO_PASSWORD` (ít nhất 8 ký tự), và `GEMINI_API_KEY` nếu có (lấy miễn phí ở aistudio.google.com):

| macOS / Linux | Windows |
|---------------|---------|
| `cp .env.example .env` | `copy .env.example .env` |

**Bước 4. Tạo chứng chỉ TLS và tài khoản mô phỏng** (chạy một lần, kết quả không được commit):

```bash
python scripts/gen_cert.py                              # -> certs/server.crt, certs/server.key
python scripts/seed_users.py alice bob carol            # -> data/users.json
python scripts/seed_users.py --prefix load --count 99   # load01..load99 cho đo tải
```

**Bước 5. Kiểm tra cài đặt:** `pytest` phải báo toàn bộ test **passed**.

## Biến môi trường

Toàn bộ cấu hình đọc từ `.env` (mẫu ở [`.env.example`](.env.example)). File `.env` nằm trong `.gitignore`, **không bao giờ commit**.

| Biến | Mặc định | Ý nghĩa |
|------|----------|---------|
| `TARGET_HOST` | `127.0.0.1` | Máy chủ mẫu: địa chỉ lắng nghe. Công cụ: địa chỉ máy chủ mẫu cần kiểm thử |
| `TARGET_TCP_PORT`, `TARGET_UDP_PORT` | `9443`, `9444` | Cổng TCP/TLS và UDP của máy chủ mẫu |
| `TARGET_MODE` | `v1` | `v1` bản đã sửa, `v0` bản có lỗi cài sẵn (chỉ dùng trong lab) |
| `TLS_CERT`, `TLS_KEY` | `certs/server.crt`, `certs/server.key` | Chứng chỉ và khóa TLS |
| `USERS_FILE` | `data/users.json` | Tài khoản mô phỏng (mật khẩu đã băm) |
| `DEMO_PASSWORD` | (trống) | Mật khẩu chung cho tài khoản mô phỏng, đo tải và fuzz |
| `FUZZ_USER` | `alice` | Tài khoản công cụ fuzz dùng cho ca cần đăng nhập |
| `AUTH_TIMEOUT`, `IDLE_TIMEOUT` | `10`, `90` | Giây chờ đăng nhập, giây không hoạt động trước khi ngắt |
| `RATE_PER_SEC`, `RATE_BURST` | `10`, `20` | Giới hạn tốc độ gửi tin mỗi client |
| `MAX_CONNECTIONS` | `2000` | Số kết nối tối đa máy chủ mẫu nhận |
| `DASHBOARD_HOST`, `DASHBOARD_PORT` | `127.0.0.1`, `8443` | Địa chỉ dashboard HTTPS/WSS |
| `MAX_LOAD_CLIENTS` | `1000` | Số client tối đa một đợt chạy qua dashboard |
| `SPEC_FILE` | `docs/PROTOCOL.md` | Đặc tả AI đọc để sinh ca |
| `AI_PROVIDER`, `AI_MODEL`, `AI_TIMEOUT` | `gemini`, `gemini-3.8-flash`, `60` | AI sinh ca; quá hạn hoặc lỗi thì dùng bộ sinh dự phòng |
| `AI_FALLBACK_MODEL` | `gemini-3.5-flash-lite` | Model dự phòng khi `AI_MODEL` hết lượt gọi (HTTP 429) hoặc quá tải (HTTP 503) |
| `GEMINI_API_KEY` | (trống) | Khóa API. Bỏ trống thì AI chạy chế độ dự phòng. **Không đẩy khóa lên repo**; mỗi người tự lấy khóa trên [AI Studio](https://aistudio.google.com/apikey) |
| `SSLKEYLOGFILE` | (tắt) | Chỉ dùng trong lab để Wireshark giải mã TLS khi chụp ảnh |

> Mặc định sử dụng `gemini-3.8-flash`. Khi gặp giới hạn lượt gọi (HTTP 429), hệ thống tự động chuyển sang `gemini-3.5-flash-lite` (hoặc bạn có thể đặt `AI_MODEL=gemini-3.5-flash-lite` trong file `.env`).

## Chạy demo

Mở 3 terminal (đều đã kích hoạt `.venv`):

```bash
# Terminal 1: máy chủ mẫu bản có lỗi (TCP/TLS 9443 + UDP 9444)
python main.py target --mode v0

# Terminal 2: fuzzing bằng dòng lệnh -> thấy danh sách lỗi (hang, dropped, wrong_reply)
python -m loadfuzz fuzz
python -m loadfuzz gen                # chạy ca do AI sinh từ docs/PROTOCOL.md

# Dừng terminal 1, chạy bản đã sửa rồi fuzz lại -> 0 lỗi
python main.py target
python -m loadfuzz fuzz

# Đo tải
python -m loadfuzz load --clients 50 --rooms 5 --messages 20
python -m loadfuzz ramp --steps 50,100,200,500,1000
python -m loadfuzz udp --clients 50 --packets 200 --interval 0.005

# Terminal 3: dashboard https://127.0.0.1:8443/docs (REST + WebSocket)
python main.py dashboard
```

Kết quả mỗi lần chạy in ra màn hình và lưu ở `results/` (JSON, và CSV độ trễ để vẽ biểu đồ).
Thử tay giao thức: `python -m client.cli --user alice` (lệnh `/join`, `/rooms`, `/history`, `/ping`, `/quit`).
Thử dashboard bằng curl (chứng chỉ tự ký nên dùng `--cacert`):

```bash
curl --cacert certs/server.crt https://localhost:8443/api/health
```

Demo hai máy trong LAN: xem [development.md](development.md#mẹo).

## Kiểm thử và đo tải

```bash
pytest                          # toàn bộ: giao thức, máy chủ mẫu v0/v1, 60 client TCP, 50 client UDP, fuzz, AI, dashboard
pytest tests/test_fuzz.py -q    # chỉ chạy một nhóm test
```

Kế hoạch đo cho trọng tâm báo cáo: [docs/TASKS.md](docs/TASKS.md). Cách chụp Wireshark: [docs/PROTOCOL.md](docs/PROTOCOL.md#10-chụp-wireshark-cho-báo-cáo).

## Cấu trúc thư mục

```text
LTM--Group-8/
├── main.py              # Điểm vào: python main.py target | dashboard
├── common/              # Dùng chung: giao thức (định khung, loại thông điệp, mã lỗi), TLS
├── target/              # Máy chủ mẫu cần kiểm thử: TCP/TLS chat, UDP probe, xác thực, cấu hình v0/v1
├── loadfuzz/            # Bộ công cụ: sinh tải TCP/UDP, ca fuzz, chạy fuzz, dòng lệnh (python -m loadfuzz)
│   └── ai/              # AI sinh ca kiểm thử từ đặc tả, bộ sinh dự phòng, chống prompt injection
├── dashboard/           # REST + WebSocket để chạy đợt đo và xem tiến độ
├── client/              # Thư viện client đúng giao thức + client dòng lệnh để thử tay
├── scripts/             # Tạo chứng chỉ, tạo tài khoản mô phỏng
├── tests/               # pytest
├── docs/                # SPEC, PROTOCOL, TASKS, đối chiếu báo cáo, mẫu README.txt cho Drive
├── data/                # users.json sinh ra khi chạy (không commit)
├── .github/             # CI (job build), Dependabot, mẫu PR, mẫu issue
├── .env.example         # Mẫu biến môi trường (copy thành .env)
├── requirements.txt     # Thư viện chạy
├── requirements-dev.txt # Thư viện chạy + kiểm thử
├── CONTRIBUTING.md      # Quy tắc nhóm: nhánh, commit, PR, review
└── development.md       # Ghi chú khi phát triển
```

Không có trong repo (sinh ra khi chạy, đã nằm trong `.gitignore`): `.env`, `.venv/`, `certs/`, `data/users.json`, `results/`, file `.pcap`, nhật ký AI cá nhân.

## Đáp ứng yêu cầu của giảng viên

| # | Yêu cầu chung | Ở đâu |
|---|---------------|-------|
| 1 | Socket, giao thức tự thiết kế, định khung, nhiều client | `common/protocol.py`, `target/tcp_server.py`, `target/udp_probe.py`, `loadfuzz/load.py` |
| 2 | Dịch vụ hiện đại | `dashboard/app.py` (REST + WebSocket) |
| 3 | AI có ích, app vẫn chạy khi AI lỗi | `loadfuzz/ai/generator.py` (bộ ca dự phòng `FALLBACK_CASES`) |
| 4 | TLS, đăng nhập, khóa trong biến môi trường, chống prompt injection | `common/tls.py`, `target/auth.py`, `.env.example`, `loadfuzz/ai/guard.py` |
| 5 | Kiểm thử tự động, ảnh Wireshark, ≥ 50 client | `tests/`, CI, `loadfuzz/load.py`, `loadfuzz/udp_load.py`, PROTOCOL mục 10 |
| 6 | Chỉ dữ liệu mô phỏng, chạy trong mạng lab | `scripts/seed_users.py`; dashboard không nhận địa chỉ đích từ người dùng |

Tài liệu: [SPEC](docs/SPEC.md) · [PROTOCOL](docs/PROTOCOL.md) · [TASKS](docs/TASKS.md) · [Đối chiếu 10 mục báo cáo và 5 thành phần nộp](docs/README.md)

## Thành viên và phân công

| Họ tên | MSSV | GitHub | Vai trò | Phần phụ trách chính |
|--------|------|--------|---------|----------------------|
| Đào Lê Thông (nhóm trưởng) | | youngtlee123 | R1 | Giao thức, máy chủ mẫu, fuzz UDP |
| Nguyễn Hoàng Phú | | phu031 | R2 | Sinh tải, dashboard |
| Huỳnh Quốc Thành | | thanhhq8194-spec | R4 | Fuzz TCP, client, bảng ca kiểm thử |
| Phùng Minh Thuận | | thuanpm5622 | R3 | AI sinh ca, đăng nhập, TLS |

Vai trò: **R1** giao thức và máy chủ mẫu (`common/`, `target/`) · **R2** sinh tải và dashboard (`client/`, `loadfuzz/load.py`, `loadfuzz/udp_load.py`, `dashboard/`) ·
**R3** AI và bảo mật (`loadfuzz/ai/`, `target/auth.py`, TLS) · **R4** fuzzing, đo kiểm, báo cáo (`loadfuzz/fuzz.py`, `loadfuzz/udp_fuzz.py`, `tests/`, `docs/`).

Mỗi thành viên đều phải có commit trên GitHub. Mã nguồn có sự hỗ trợ của trợ lý AI; nhóm đặc tả, kiểm chứng
và giải thích được toàn bộ mã (xem mục 8 báo cáo và nhật ký AI).

## Thông tin nộp bài

| Mục | Giá trị |
|-----|---------|
| Nhóm | 8 |
| Kho GitHub | https://github.com/youngtlee123/LTM--Group-8 |
| Thư mục Google Drive | _(dán link, để chế độ "Bất kỳ ai có đường liên kết – Người xem")_ |
| Mã commit cuối | _(điền kết quả `git rev-parse HEAD` lúc đóng gói)_ |
| Hạn nộp | 23h59 ngày 15/02/2027 |

Đóng gói mã nguồn trùng commit cuối, không kèm `.env`, `.venv`, `certs/`, `data/users.json`, `results/`:

```bash
git archive --format=zip -o MANGUON_B16_Nhom8.zip HEAD   # chỉ lấy file đã commit
git rev-parse HEAD                                        # ghi mã này vào README.txt trên Drive
```

Mẫu `README.txt` cho thư mục Drive: [docs/README_DRIVE_TEMPLATE.txt](docs/README_DRIVE_TEMPLATE.txt).
