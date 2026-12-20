"""Dòng lệnh gửi/nhận tin.

Ví dụ (PowerShell):
    $env:CHAT_PASSWORD = "..."
    python -m client.cli --user alice --cafile certs/server.crt send general "xin chào"
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys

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
        event = await client.next_event()  # chờ mãi, không thoát sau 30 s
        if event["type"] == T.MSG:
            print(f'[{event["data"]["from"]}] {event["data"]["text"]}')
            received += 1
        elif event["type"] == T.ERROR:
            raise ChatError(event["data"].get("code", 0), event["data"].get("message", ""))
        elif event["type"] == CLOSED:
            raise ConnectionError("máy chủ đã đóng kết nối")


ACTIONS = {"rooms": do_rooms, "send": do_send, "history": do_history, "listen": do_listen}


async def run(args, client_factory=ChatClient) -> None:
    client = client_factory(args.host, args.port, args.cafile)
    try:
        await client.connect()
        await client.login(args.user, get_password())
        await ACTIONS[args.action](client, args)
    finally:
        await client.close()


def main(argv=None, client_factory=ChatClient) -> None:
    try:  # doc CHAT_USER, CHAT_CAFILE, CHAT_PASSWORD tu .env neu co
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass
    args = build_parser().parse_args(argv)
    if not args.user:
        sys.exit("Thiếu --user hoặc biến CHAT_USER")
    if not args.cafile:
        sys.exit("Thiếu --cafile hoặc biến CHAT_CAFILE (chứng chỉ của máy chủ)")
    try:
        asyncio.run(run(args, client_factory))
    except ChatError as exc:
        sys.exit(f"Lỗi {exc.code}: {exc.message}")
    except (ConnectionError, TimeoutError, OSError) as exc:
        sys.exit(f"Mất kết nối: {exc}")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
