import argparse
import json
from pathlib import Path

from target.auth import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description="Tao du lieu user mau voi mat khau bam PBKDF2")
    parser.add_argument("users", nargs="*", help="Danh sach username (vi du: alice bob)")
    parser.add_argument("--prefix", default="", help="Tien to ten user (vi du: load)")
    parser.add_argument("--count", type=int, default=0, help="So luong user theo prefix (vi du: 99)")
    parser.add_argument("--password", default="password123", help="Mat khau mac dinh")
    parser.add_argument("--out", default="data/users.json", help="Duong dan file JSON dau ra")
    args = parser.parse_args()

    usernames = list(args.users)
    if args.prefix and args.count > 0:
        for i in range(1, args.count + 1):
            usernames.append(f"{args.prefix}{i}")

    if not usernames:
        usernames = ["alice", "bob"]

    data = {u: hash_password(args.password) for u in usernames}

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Da tao {len(data)} user tai {out_path}")


if __name__ == "__main__":
    main()