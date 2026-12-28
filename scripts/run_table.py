import asyncio, json, sys
from pathlib import Path

from loadfuzz.ai.generator import generate_fuzz_cases
from loadfuzz.fuzz import ai_cases, run_fuzz
from loadfuzz.settings import Settings

Path("results").mkdir(exist_ok=True)
saved = Path("results/ai_cases.json")
if not saved.exists():  # sinh một lần, dùng chung cho v0 và v1
    saved.write_text(json.dumps(generate_fuzz_cases()), encoding="utf-8")

async def main(label):
    s = Settings.from_env()
    base = await run_fuzz(s)
    ai = await run_fuzz(s, ai_cases(json.loads(saved.read_text(encoding="utf-8"))))
    rows = base["results"] + ai["results"]
    Path(f"results/{label}.json").write_text(json.dumps({"results": rows}), encoding="utf-8")

asyncio.run(main(sys.argv[1]))
