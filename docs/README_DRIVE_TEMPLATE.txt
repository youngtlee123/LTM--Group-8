B16 - BO KIEM THU TAI VA FUZZING CHO GIAO THUC TU THIET KE
Do an nhom mon Lap trinh mang, HK1 2026-2027, lop 012012301305, NHOM 8

Thanh vien:
  1. Dao Le Thong (nhom truong)   MSSV: ____________   Vai tro: ____
  2. Nguyen Hoang Phu             MSSV: ____________   Vai tro: ____
  3. Huynh Quoc Thanh             MSSV: ____________   Vai tro: ____
  4. Phung Minh Thuan             MSSV: ____________   Vai tro: ____

Link GitHub:  https://github.com/____/____
Ma commit cuoi (trung voi tep zip): ________________________________________

Cau truc thu muc:
  01_BaoCao/   BCKT_B16_Nhom8.docx   (ban sao tep nop tren Moodle)
  02_Slide/    SLIDE_B16_Nhom8.pptx
  03_AI_Log/   AI_LOG_B16_Nhom8.xlsx va cac tep xuat phien chat voi AI
  04_MaNguon/  MANGUON_B16_Nhom8.zip (trung ma commit cuoi o tren)

Chay nhanh (chi tiet trong README.md cua ma nguon):
  python -m venv .venv && .venv\Scripts\activate   (Linux/macOS: source .venv/bin/activate)
  pip install -r requirements.txt
  copy .env.example .env  roi dat DEMO_PASSWORD
  python scripts/gen_cert.py
  python scripts/seed_users.py alice bob carol
  python scripts/seed_users.py --prefix load --count 99
  python main.py target --mode v0      (terminal 1)
  python -m loadfuzz fuzz               (terminal 2)
