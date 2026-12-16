# Quy tắc làm việc nhóm 8 (đề B16)

Tài liệu cho mọi thành viên. Đọc hết một lần trước khi commit lần đầu.

## Tóm tắt 8 quy tắc

1. **Không push thẳng vào `main`.** Mọi thay đổi đi qua Pull Request (repo đã chặn bằng Ruleset).
2. **Mỗi việc một nhánh**, tên `feature/ten-viec` hoặc `fix/ten-loi` (chữ thường, không dấu, nối bằng `-`). Ví dụ: `feature/udp-fuzz-cases`, `fix/ramp-timeout`.
3. **Luôn `git pull` `main` mới nhất trước khi bắt đầu** một việc, để có code mới của bạn cùng nhóm.
4. **Commit nhỏ, thường xuyên, message tiếng Anh rõ nghĩa**: `Add UDP flood fuzz case`, không viết `update`, `fix`, `abc`.
5. **Không bao giờ commit bí mật**: `.env`, khóa API, mật khẩu, `certs/`, `data/users.json` (đã có trong `.gitignore`; CI cũng quét).
6. **Mở PR và thêm Tle (`youngtlee123`) làm Reviewer.** Chỉ merge khi **Tle đã Approve** và **CI `build` xanh**. Không tự merge PR của mình. PR của Tle do một thành viên khác Approve.
7. **Chạy `pytest` trên máy trước khi push.** CI chạy đúng lệnh này.
8. **Báo nhóm trước khi merge thay đổi lớn** (giao thức trong `common/protocol.py`, `target/config.py`, `.github/`, `requirements*.txt`). Xung đột thì hỏi người viết phần kia, không đoán.

## Chuẩn bị một lần

```bash
git config --global user.name "Ho Ten Cua Ban"
git config --global user.email "email-github-cua-ban@example.com"   # cùng email GitHub để commit hiện đúng người
git config --global pull.rebase false

git clone https://github.com/youngtlee123/LTM--Group-8.git
cd LTM--Group-8
python -m venv .venv
.venv\Scripts\activate            # Windows PowerShell; Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env            # Linux/macOS: cp .env.example .env, rồi đặt DEMO_PASSWORD
```

Lần đầu push, Git hỏi đăng nhập: dùng GitHub Desktop, `gh auth login` hoặc Personal Access Token (mật khẩu GitHub không dùng được).

## Quy trình mỗi việc

```bash
git checkout main
git pull origin main                       # quy tắc 3
git checkout -b feature/ten-viec           # quy tắc 2
# ... sửa code, viết test ...
pytest                                     # quy tắc 7
git status                                 # kiểm tra không có .env, certs/, data/users.json, results/
git add <cac-file-cua-minh>
git commit -m "Add ramp step CPU sampling"  # quy tắc 4
git push -u origin feature/ten-viec
```

Rồi trên GitHub:

1. Bấm **Compare & pull request**. `base: main`, `compare: feature/ten-viec`.
2. Tiêu đề PR tiếng Anh, ngắn. Điền mẫu PR (đã làm gì, cách kiểm tra, checklist).
3. Ô **Reviewers** bên phải: `youngtlee123` được thêm tự động nhờ `.github/CODEOWNERS`; nếu chưa có thì tự chọn (quy tắc 6).
4. Bấm **Create pull request**, đợi CI `build` chạy.
5. CI đỏ: bấm **Details**, sửa trên máy, `git push` lại. Không tắt hay bỏ test để CI xanh.
6. Tle review: có góp ý thì sửa và push tiếp trên cùng nhánh; khi Tle **Approve** và CI xanh, Tle bấm **Merge pull request** (kiểu *Create a merge commit*, để giữ nguyên từng commit của bạn trên `main`).
7. Sau khi merge:

```bash
git checkout main
git pull origin main
git branch -d feature/ten-viec
```

### Khi `main` đã có code mới trong lúc bạn đang làm

```bash
git fetch origin
git merge origin/main
# sửa xung đột nếu có (hỏi người viết phần kia), rồi:
git add . && git commit
git push
```

Hoặc bấm **Update branch** trên trang PR.

## Nhật ký AI (bắt buộc khi nộp bài)

Sau mỗi buổi làm có dùng AI, mỗi thành viên ghi một file Excel theo mẫu `AI_LOG_B16_Nhom8_mau_trong.xlsx`,
đặt tên `AI_LOG_B16_<Ten>_<ddmmyyyy>.xlsx`, lưu trên máy (không để trong repo) và gửi vào nhóm Zalo.
R4 gộp mỗi tuần thành `AI_LOG_B16_Nhom8.xlsx` trên Drive `03_AI_Log/`. Mỗi dòng: ngày, thành viên, công cụ AI, prompt,
kết quả, phần đã dùng, nhóm đã kiểm chứng hoặc sửa gì.

## Jira (tùy chọn)

Board Jira hiện có key `SCRUM`. Nếu dùng, kéo thẻ To Do → In Progress (khi tạo nhánh) → In Review (khi mở PR) → Done (khi merge),
và dán link PR vào comment của thẻ.

## Sự cố thường gặp

| Tình huống | Cách xử lý |
| --- | --- |
| Lỡ commit vào `main` trên máy (chưa push) | `git branch feature/ten-viec` rồi `git reset --hard origin/main`, sau đó `git checkout feature/ten-viec` |
| `git push` vào `main` bị từ chối | Đúng như mong đợi (Ruleset). Tạo nhánh và mở PR |
| `git push` nhánh bị rejected | `git pull`, sửa xung đột, push lại |
| Lỡ commit `.env` hoặc khóa API (chưa push) | `git rm --cached .env`, `git commit --amend`. **Đã push** thì báo Tle ngay và **thu hồi khóa** trên trang nhà cung cấp |
| CI đỏ ở bước "Check that no secrets are committed" | Có file `.env` hoặc chuỗi giống khóa API trong commit: gỡ ra rồi push lại |
| PR đứng yên dù CI xanh | Chưa có Approve của Tle, hoặc nhánh cũ: bấm **Update branch** |
