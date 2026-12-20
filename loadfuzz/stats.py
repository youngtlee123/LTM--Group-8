"""Thống kê dùng chung cho các lệnh đo: phân vị, tóm tắt độ trễ, lưu JSON/CSV."""

from __future__ import annotations

import csv
import json
import math
import time
from pathlib import Path
from typing import Iterable, Sequence


def percentile(sorted_values: Sequence[float], p: float) -> float:
    """Phân vị p (0..100) theo phương pháp nearest-rank. Danh sách rỗng trả 0.0."""
    if not sorted_values:
        return 0.0
    rank = max(1, math.ceil(p / 100.0 * len(sorted_values)))
    return float(sorted_values[min(rank, len(sorted_values)) - 1])


def summarize(values: Iterable[float]) -> dict[str, float]:
    """count, min, mean, p50, p95, p99, max (đơn vị giữ nguyên như đầu vào)."""
    data = sorted(values)
    if not data:
        return {"count": 0, "min": 0.0, "mean": 0.0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
    return {
        "count": len(data),
        "min": round(data[0], 3),
        "mean": round(sum(data) / len(data), 3),
        "p50": round(percentile(data, 50), 3),
        "p95": round(percentile(data, 95), 3),
        "p99": round(percentile(data, 99), 3),
        "max": round(data[-1], 3),
    }


def fmt_latency(s: dict[str, float]) -> str:
    return f"p50={s['p50']:.2f} ms  p95={s['p95']:.2f} ms  p99={s['p99']:.2f} ms  (n={int(s['count'])})"


def save_results(kind: str, result: dict, latencies_ms: Sequence[float] = (), out_dir: str | Path = "results") -> Path:
    """Lưu kết quả JSON (và CSV độ trễ nếu có) vào out_dir. Trả đường dẫn file JSON."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    json_path = out / f"{kind}_{stamp}.json"
    json_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    if latencies_ms:
        with open(out / f"{kind}_{stamp}_latency.csv", "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["index", "latency_ms"])
            writer.writerows(enumerate((round(v, 3) for v in latencies_ms), start=1))
    return json_path
