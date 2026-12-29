"""Dashboard REST + WebSocket (PROTOCOL mục 9). Chạy: python main.py dashboard.

Đích kiểm thử chỉ lấy từ .env (TARGET_HOST, cổng), không nhận từ người dùng.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from common import protocol as P
from common.protocol import ErrorCode, ProtocolError
from dashboard.runs import RUN_TIMEOUT, Busy, Run, RunManager, RunRequest
from loadfuzz.load import DEFAULT_USERS
from loadfuzz.session import Session, make_ssl_context
from loadfuzz.settings import Settings
from target.auth import AuthService
from target.config import Config

WS_AUTH_TIMEOUT = 10.0
WS_UNAUTHORIZED = 4401
WS_NOT_FOUND = 4404
STATIC_DIR = Path(__file__).parent / "static"
# Trang giao diện chỉ tải file của chính dashboard (không dùng CDN, chạy được trong mạng lab)
UI_HEADERS = {"Content-Security-Policy": "default-src 'self'", "X-Content-Type-Options": "nosniff"}


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


async def target_alive(settings: Settings, timeout: float = 3.0) -> bool:
    session = Session()
    try:
        await session.open(settings.host, settings.tcp_port, make_ssl_context(settings.cafile),
                           settings.server_name, timeout)
        reply = await session.request(P.T.PING, timeout=timeout)
        return reply.get("type") == P.T.PONG
    except Exception:  # noqa: BLE001 - mọi lỗi đều nghĩa là máy chủ mẫu không sẵn sàng
        return False
    finally:
        await session.close()


def build_app(settings: Settings, auth: AuthService, max_clients: int = 1000,
              users: int = DEFAULT_USERS, out_dir: str | Path | None = "results",
              run_timeout: float = RUN_TIMEOUT) -> FastAPI:
    manager = RunManager(settings, users, out_dir, run_timeout)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await manager.close()

    app = FastAPI(title="B16 dashboard", lifespan=lifespan)

    def current_user(authorization: str = Header("")) -> str:
        scheme, _, token = authorization.partition(" ")
        user = auth.resolve_token(token) if scheme.lower() == "bearer" else None
        if user is None:
            raise HTTPException(401, "cần đăng nhập", headers={"WWW-Authenticate": "Bearer"})
        return user

    def find_run(run_id: str) -> Run:
        run = manager.runs.get(run_id)
        if run is None:
            raise HTTPException(404, "không có đợt này")
        return run

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers=UI_HEADERS)

    @app.post("/api/login")
    async def login(body: LoginRequest) -> dict:
        try:
            user = await auth.login(body.username, body.password)
        except ProtocolError as exc:
            if exc.code == ErrorCode.LOCKED:
                raise HTTPException(423, "tài khoản tạm khóa, thử lại sau") from None
            raise HTTPException(401, "sai tên đăng nhập hoặc mật khẩu") from None
        return {"token": auth.issue_token(user)}

    @app.get("/api/health")
    async def health() -> dict:
        ai = "llm" if os.getenv("GEMINI_API_KEY", "").strip() else "fallback-only"
        return {"status": "ok", "target_alive": await target_alive(settings), "ai": ai}

    @app.post("/api/runs", status_code=202)
    async def create_run(body: RunRequest, user: str = Depends(current_user)) -> dict:
        try:
            body.check_limit(max_clients)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        if body.kind != "udp" and not settings.password:  # load, ramp, fuzz đều đăng nhập
            raise HTTPException(503, "máy chạy dashboard thiếu DEMO_PASSWORD trong .env")
        try:
            run = manager.start(body, user)
        except Busy:
            raise HTTPException(409, "đang có đợt khác chạy") from None
        return {"id": run.id}

    @app.get("/api/runs")
    async def list_runs(_user: str = Depends(current_user)) -> list[dict]:
        return [run.summary() for run in reversed(manager.runs.values())]

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str, _user: str = Depends(current_user)) -> dict:
        return find_run(run_id).detail()

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel_run(run_id: str, user: str = Depends(current_user)) -> dict:
        run = find_run(run_id)
        if run.owner != user:
            raise HTTPException(403, "chỉ người tạo đợt mới được hủy")
        if run.status != "running":
            raise HTTPException(409, "đợt này đã kết thúc")
        await manager.cancel(run)
        return {"id": run.id, "status": run.status}

    @app.websocket("/ws/runs/{run_id}")
    async def watch_run(ws: WebSocket, run_id: str) -> None:
        await ws.accept()
        try:
            first = await asyncio.wait_for(ws.receive_json(), WS_AUTH_TIMEOUT)
            token = first.get("token") if isinstance(first, dict) else None
            if not isinstance(token, str) or auth.resolve_token(token) is None:
                await ws.close(WS_UNAUTHORIZED)
                return
            run = manager.runs.get(run_id)
            if run is None:
                await ws.close(WS_NOT_FOUND)
                return
            queue = run.subscribe()
            try:
                while True:
                    event = await queue.get()
                    await ws.send_json(event)
                    if event["type"] == "done":
                        break
            finally:
                run.listeners.discard(queue)
            await ws.close()
        except WebSocketDisconnect:
            pass
        except (asyncio.TimeoutError, ValueError, KeyError):
            await ws.close(WS_UNAUTHORIZED)  # không gửi token đúng hạn hoặc khung không phải JSON

    return app


def build_app_from_env() -> FastAPI:
    cfg = Config.from_env()
    if not Path(cfg.users_file).exists():
        raise SystemExit(f"Missing {cfg.users_file}. Run: python scripts/seed_users.py ...")
    return build_app(Settings.from_env(), AuthService.from_file(cfg.users_file),
                     max_clients=int(os.getenv("MAX_LOAD_CLIENTS", "1000")))
