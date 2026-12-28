"""Chạy bộ fuzz và ca AI với một bản máy chủ, lưu results/<v0|v1>.json.

Cách dùng (chạy ở thư mục gốc repo): python scripts/run_table.py v0|v1
"""

import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from loadfuzz.ai.generator import generate_fuzz_cases
from loadfuzz.fuzz import ai_cases, run_fuzz
from loadfuzz.settings import Settings


async def run(label: str) -> None:
    Path("results").mkdir(exist_ok=True)
    saved = Path("results/ai_cases.json")
    if not saved.exists():  # sinh một lần, dùng chung cho v0 và v1
        saved.write_text(json.dumps(generate_fuzz_cases()), encoding="utf-8")
    settings = Settings.from_env()
    base = await run_fuzz(settings)
    ai = await run_fuzz(settings, ai_cases(json.loads(saved.read_text(encoding="utf-8"))))
    out = Path(f"results/{label}.json")
    out.write_text(json.dumps({"results": base["results"] + ai["results"]}), encoding="utf-8")
    print(f"Đã lưu: {out}")


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("v0", "v1"):
        print("Cách dùng: python scripts/run_table.py v0|v1", file=sys.stderr)
        return 2
    logging.basicConfig(format="%(message)s")
    logging.getLogger("loadfuzz.ai").setLevel(logging.INFO)  # hiện token, thời gian, lý do lỗi AI
    asyncio.run(run(sys.argv[1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
