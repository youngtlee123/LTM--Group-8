import argparse
import getpass
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from target.auth import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed users JSON file")
    parser.add_argument("users", nargs="*", help="Explicit usernames (e.g. alice bob)")
    parser.add_argument("--prefix", default=None, help="Prefix for generated users (e.g. load)")
    parser.add_argument("--count", type=int, default=0, help="Number of generated users")
    parser.add_argument("--password", default=None, help="Password (default: DEMO_PASSWORD in .env)")
    parser.add_argument("--out", default="data/users.json", help="Output JSON path")
    args = parser.parse_args()

    usernames = list(args.users)
    if args.prefix and args.count > 0:
        for i in range(1, args.count + 1):
            usernames.append(f"{args.prefix}{i:02d}")

    if not usernames:
        parser.error("Provide usernames or --prefix with --count")

    load_dotenv()
    password = args.password or os.getenv("DEMO_PASSWORD") or None
    if password is None:
        password = getpass.getpass("Enter password for seeded users: ")
    if not password:
        parser.error("Password cannot be empty")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, str] = {}
    if out_path.exists():
        data = json.loads(out_path.read_text(encoding="utf-8"))
    for u in usernames:
        data[u] = hash_password(password)
    out_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(f"Seeded {len(usernames)} users to {out_path} (total {len(data)})")


if __name__ == "__main__":
    main()