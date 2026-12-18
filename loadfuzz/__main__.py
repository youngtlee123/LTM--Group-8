from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path

from loadfuzz.load import format_report, run_load, run_ramp
from loadfuzz.udp_load import run_udp_load


def _parse_steps(raw: str) -> list[int]:
    return [int(x.strip()) for x in raw.split(",") if x.strip()]


def _save_result(out_dir: str, prefix: str, payload: dict) -> Path:
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{prefix}.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="loadfuzz", description="B16 load and UDP generator CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--host", default="127.0.0.1")
    common.add_argument("--port", type=int, default=8443)
    common.add_argument("--out-dir", default="results")

    p_load = sub.add_parser("load", parents=[common])
    p_load.add_argument("--clients", type=int, default=50)
    p_load.add_argument("--messages", type=int, default=20)
    p_load.add_argument("--room", default="general")
    p_load.add_argument("--username", default="demo")
    p_load.add_argument("--password", default=os.getenv("DEMO_PASSWORD", ""))
    p_load.add_argument("--cafile", default=None)
    p_load.add_argument("--no-tls", action="store_true")

    p_ramp = sub.add_parser("ramp", parents=[common])
    p_ramp.add_argument("--steps", default="50,100,200")
    p_ramp.add_argument("--messages", type=int, default=10)
    p_ramp.add_argument("--delay", type=float, default=0.2)
    p_ramp.add_argument("--room", default="general")
    p_ramp.add_argument("--username", default="demo")
    p_ramp.add_argument("--password", default=os.getenv("DEMO_PASSWORD", ""))
    p_ramp.add_argument("--cafile", default=None)
    p_ramp.add_argument("--no-tls", action="store_true")

    p_udp = sub.add_parser("udp", parents=[common])
    p_udp.add_argument("--packets", type=int, default=200)
    p_udp.add_argument("--interval", type=float, default=0.005)
    p_udp.add_argument("--timeout", type=float, default=0.5)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "load":
        metrics = asyncio.run(
            run_load(
                host=args.host,
                port=args.port,
                clients=args.clients,
                messages=args.messages,
                room=args.room,
                username=args.username,
                password=args.password,
                cafile=args.cafile,
                use_tls=not args.no_tls,
            )
        )
    elif args.command == "ramp":
        metrics = asyncio.run(
            run_ramp(
                host=args.host,
                port=args.port,
                steps=_parse_steps(args.steps),
                messages_per_step=args.messages,
                step_delay_s=args.delay,
                room=args.room,
                username=args.username,
                password=args.password,
                cafile=args.cafile,
                use_tls=not args.no_tls,
            )
        )
    else:
        metrics = asyncio.run(
            run_udp_load(
                host=args.host,
                port=args.port,
                packets=args.packets,
                interval_s=args.interval,
                timeout_s=args.timeout,
            )
        )

    data = metrics.to_dict()
    saved = _save_result(args.out_dir, args.command, data)
    print(format_report(metrics))
    print(f"Saved: {saved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())