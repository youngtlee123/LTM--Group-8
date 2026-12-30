"""Dòng lệnh: python -m loadfuzz load | ramp | udp | udp-fuzz | fuzz | gen | table
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from .ai.generator import generate_fuzz_cases
from .fuzz import ai_cases, run_fuzz, write_table
from .load import DEFAULT_USERS, run_load, run_ramp
from .settings import Settings
from .stats import fmt_latency, save_results
from .udp_fuzz import run_udp_fuzz
from .udp_load import run_udp


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m loadfuzz", description="B16: sinh tải TCP/TLS và UDP")
    p.add_argument("--host", help="địa chỉ máy chủ mẫu (mặc định TARGET_HOST)")
    p.add_argument("--server-name", help="tên kiểm tra chứng chỉ (mặc định = host)")
    p.add_argument("--out", default="results", help="thư mục lưu kết quả (mặc định results/)")
    p.add_argument("--no-save", action="store_true", help="không ghi file kết quả")
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("load", help="nhiều client gửi tin cùng lúc")
    a.add_argument("--clients", type=int, default=50)
    a.add_argument("--rooms", type=int, default=5)
    a.add_argument("--messages", type=int, default=20, help="số tin mỗi client")
    a.add_argument("--interval", type=float, default=0.15, help="giây giữa hai tin (>= 0.1 để không bị 429)")
    a.add_argument("--users", type=int, default=DEFAULT_USERS, help="số tài khoản load01.. đã tạo")

    b = sub.add_parser("ramp", help="tăng dần số kết nối, tìm ngưỡng")
    b.add_argument("--steps", default="50,100,200,500,1000", help="danh sách số kết nối, cách nhau bằng dấu phẩy")
    b.add_argument("--threshold", type=float, default=0.99, help="dừng khi tỷ lệ thành công thấp hơn mức này")
    b.add_argument("--users", type=int, default=DEFAULT_USERS)
    b.add_argument("--server-pid", type=int, help="PID máy chủ mẫu để đo CPU/RAM (mặc định tự tìm theo cổng)")

    c = sub.add_parser("udp", help="gửi gói UDP, đo RTT và mất gói")
    c.add_argument("--clients", type=int, default=50)
    c.add_argument("--packets", type=int, default=200, help="số gói mỗi client")
    c.add_argument("--interval", type=float, default=0.005, help="giây giữa hai gói")

    f = sub.add_parser("udp-fuzz", help="gửi gói UDP sai, kiểm tra máy chủ bỏ qua và vẫn sống")
    f.add_argument("--wait", type=float, default=0.5, help="giây chờ phản ứng mỗi ca")
    f.add_argument("--seed", type=int, default=16, help="seed sinh dữ liệu ngẫu nhiên (chạy lại y hệt)")
    for name, text in (("fuzz", "31 ca fuzz TCP/UDP + L7"), ("gen", "chạy ca do AI sinh")):
        g = sub.add_parser(name, help=text)
        g.add_argument("--user", default="load01")
        g.add_argument("--wait", type=float, default=3.0)

    t = sub.add_parser("table", help="ghép kết quả v0 và v1 thành bảng CSV")
    t.add_argument("v0_json")
    t.add_argument("v1_json")
    return p


def _settings(args: argparse.Namespace) -> Settings:
    s = Settings.from_env()
    if args.host:
        s.host = args.host
    if args.server_name:
        s.server_name = args.server_name
    return s


def print_load(r: dict) -> None:
    print(f"Kết nối: {r['connected']}/{r['params']['clients']}  lỗi: {r['connect_failures'] or '-'}")
    print(f"Bắt tay TLS: {fmt_latency(r['connect_ms'])}")
    print(f"Đăng nhập:   {fmt_latency(r['auth_ms'])}")
    print(f"Tin gửi {r['sent']}, ACK {r['acked']}, lỗi máy chủ: {r['server_errors'] or '-'}")
    print(f"Giao tin: {r['delivered']}/{r['expected_deliveries']} = {r['delivery_rate']:.2%}")
    print(f"Thông lượng: {r['throughput_msgs_per_s']} tin/s gửi, {r['deliveries_per_s']} tin/s phát tán")
    print(f"Độ trễ ACK:      {fmt_latency(r['ack_rtt_ms'])}")
    print(f"Độ trễ phát tán: {fmt_latency(r['broadcast_latency_ms'])}")


def print_ramp(r: dict) -> None:
    for s in r["steps"]:
        print(f"{s['connections']:>5} kết nối: {s['success_rate']:.1%} ok, kết nối {fmt_latency(s['connect_ms'])}")
        if s["server"]:
            v = s["server"]
            print(f"      máy chủ: CPU TB {v['cpu_avg_percent']}%, đỉnh {v['cpu_peak_percent']}%, "
                  f"RAM đỉnh {v['rss_max_mb']} MB")
    if r["stopped_at"]:
        print(f"Dừng ở {r['stopped_at']} kết nối. Tối đa ổn định: {r['max_ok_connections']}. Nguyên nhân: {r['limit_reason']}")
    else:
        print(f"Không chạm ngưỡng. Tối đa đã thử: {r['max_ok_connections']} kết nối")


def print_udp(r: dict) -> None:
    print(f"Gửi {r['sent']}, nhận {r['received']}, mất {r['lost']} ({r['loss_rate']:.2%}), "
          f"trùng {r['duplicates']}, sai thứ tự {r['out_of_order']}")
    print(f"Thông lượng: {r['throughput_pkts_per_s']} gói/s")
    print(f"RTT: {fmt_latency(r['rtt_ms'])}")


def print_udp_fuzz(r: dict) -> None:
    for c in r["results"]:
        mark = "OK " if c["ok"] else "LỖI"
        print(f"[{mark}] {c['name']:<20} {c['group']:<11} kỳ vọng {c['expected']:<8} thực tế {c['reaction']}")
    print(f"Tổng {r['cases']} ca, {r['bugs']} lỗi")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(format="%(message)s")
    logging.getLogger("loadfuzz.ai").setLevel(logging.INFO)  # hiện token, thời gian, lý do lỗi AI
    if args.command == "table":
        print(f"Đã lưu: {write_table(args.v0_json, args.v1_json)}")
        return 0
    settings = _settings(args)
    if args.command in ("load", "ramp", "fuzz", "gen") and not settings.password:
        print("Thiếu DEMO_PASSWORD trong .env", file=sys.stderr)
        return 2
    log = lambda m: print(m, flush=True)  # noqa: E731
    if args.command == "load":
        result = asyncio.run(run_load(settings, args.clients, args.rooms, args.messages, args.interval,
                                      args.users, progress=log))
        print_load(result)
    elif args.command == "ramp":
        steps = [int(x) for x in args.steps.split(",") if x.strip()]
        result = asyncio.run(run_ramp(settings, steps, args.users, args.threshold, progress=log,
                                      server_pid=args.server_pid))
        print_ramp(result)
    elif args.command in ("fuzz", "gen"):
        cases = ai_cases(generate_fuzz_cases()) if args.command == "gen" else None
        result = asyncio.run(run_fuzz(settings, cases, args.user, args.wait))
        print_udp_fuzz(result)
    elif args.command == "udp-fuzz":
        result = asyncio.run(run_udp_fuzz(settings, args.wait, args.seed))
        if result["unreachable"]:
            print(f"Không nhận được ECHO từ {settings.host}:{settings.udp_port}. Máy chủ mẫu đã chạy chưa?",
                  file=sys.stderr)
            return 1
        print_udp_fuzz(result)
    else:
        result = asyncio.run(run_udp(settings, args.clients, args.packets, args.interval))
        print_udp(result)
    lat = result.pop("_latencies_ms", [])
    if not args.no_save:
        print(f"Đã lưu: {save_results(args.command, result, lat, args.out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
