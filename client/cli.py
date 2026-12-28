"""Dòng lệnh gửi/nhận tin.

Ví dụ:
    $env:CHAT_PASSWORD="..." python -m client.cli --user alice --cafile certs/server.crt send general "xin chào"
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys

from dotenv import load_dotenv

from client.connection import CLOSED, ChatClient, ChatError
from common.protocol import T


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="chat")
    p.add_argument("--host", default="localhost")  # phải khớp tên trong chứng chỉ lab
    p.add_argument("--port", type=int, default=9443)
    p.add_argument("--cafile", default=os.getenv("CHAT_CAFILE"))
    p.add_argument("--user", default=os.getenv("CHAT_USER"))
    sub = p.add_subparsers(dest="action", required=True)
    s = sub.add_parser("send")
    s.add_argument("room")
    s.add_argument("text")
    li = sub.add_parser("listen")
    li.add_argument("room")
    li.add_argument("--count", type=int, default=0, help="số tin cần nhận rồi thoát (0 = mãi mãi)")
    h = sub.add_parser("history")
    h.add_argument("room")
    h.add_argument("--limit", type=int, default=20)
    sub.add_parser("rooms")
    return p


def get_password() -> str:
    """Mật khẩu lấy từ CHAT_PASSWORD hoặc nhập tay, không nhận qua tham số dòng lệnh."""
    return os.getenv("CHAT_PASSWORD") or getpass.getpass("Mật khẩu: ")


async def do_rooms(client, args) -> None:
    for room in await client.list_rooms():
        print(f'{room["name"]}\t{room["members"]}')


async def do_send(client, args) -> None:
    await client.join(args.room)
    print(await client.send(args.room, args.text))


async def do_history(client, args) -> None:
    for m in await client.history(args.room, args.limit):
        print(f'{m["from"]}: {m["text"]}')


async def do_listen(client, args) -> None:
    await client.join(args.room)
    received = 0
    while args.count == 0 or received < args.count:
        event = await client.next_event()  # không giới hạn thời gian: --count 0 nghe mãi
        data = event["data"]
        if event["type"] == T.MSG:
            print(f'[{data["from"]}] {data["text"]}')
            received += 1
        elif event["type"] == T.PRESENCE:
            print(f'* {data["user"]} {data["event"]} {data["room"]}')
        elif event["type"] == T.ERROR:
            print(f'Lỗi {data["code"]}: {data["message"]}', file=sys.stderr)
        elif event["type"] == CLOSED:
            raise ConnectionError(data.get("reason", "máy chủ đã đóng kết nối"))


ACTIONS = {"rooms": do_rooms, "send": do_send, "history": do_history, "listen": do_listen}


async def run(args, client_factory=ChatClient) -> None:
    client = client_factory(args.host, args.port, args.cafile)
    try:
        await client.connect()
        await client.auth(args.user, get_password())
        await ACTIONS[args.action](client, args)
    finally:
        await client.close()


def main(argv=None, client_factory=ChatClient) -> None:
    load_dotenv()
    args = build_parser().parse_args(argv)
    if not args.user:
        sys.exit("Thiếu --user hoặc biến CHAT_USER")
    if not args.cafile:
        sys.exit("Thiếu --cafile hoặc biến CHAT_CAFILE (chứng chỉ của máy chủ)")
    try:
        asyncio.run(run(args, client_factory))
    except ChatError as exc:
        sys.exit(f"Lỗi {int(exc.code)}: {exc.message}")
    except (ConnectionError, TimeoutError, OSError) as exc:
        sys.exit(f"Mất kết nối: {exc}")
    except KeyboardInterrupt:
        print()  # Ctrl+C khi đang listen là cách thoát bình thường


if __name__ == "__main__":
    main()
