from target.auth import authenticate, hash_password, save_users, verify_password


def test_hash_and_verify_password():
    hashed = hash_password("matkhau-bi-mat")
    assert hashed.startswith("pbkdf2_sha256$")
    assert verify_password("matkhau-bi-mat", hashed) is True
    assert verify_password("sai-mat-khau", hashed) is False


def test_authenticate_user(tmp_path):
    users_file = tmp_path / "users.json"
    users = {"alice": hash_password("secret123")}
    save_users(users, users_file)

    assert authenticate("alice", "secret123", users_file) is True
    assert authenticate("alice", "wrongpass", users_file) is False
    assert authenticate("bob", "secret123", users_file) is False