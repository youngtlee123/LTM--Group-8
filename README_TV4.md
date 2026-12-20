# PR client/CLI – TV4 (nhóm 8, B16)

Copy nội dung thư mục `pr1_client_cli/` vào GỐC repo, trên nhánh riêng tạo từ main:

    client/__init__.py
    client/connection.py     (thư viện, dùng common.protocol + common.tls)
    client/cli.py        (dòng lệnh: rooms | send | listen | history)
    tests/test_client.py      (17 test)

Trước khi push:

    pytest tests/test_client.py
    python scripts/check_quality.py --base origin/main     # CI chạy đúng lệnh này
    (xem CONTRIBUTING.md để biết tên nhánh và mẫu commit)

Chạy thử với server mẫu (khi TV1 merge):

    CHAT_PASSWORD=test-password-123 python -m client.cli \
        --user alice --cafile certs/server.crt rooms
