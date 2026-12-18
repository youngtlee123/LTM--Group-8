from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import os
from typing import Any, Callable, Coroutine, Literal
import uuid

from fastapi import Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

RunMode = Literal["load", "ramp", "udp", "fuzz"]
EmitFn = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]
RunnerFn = Callable[["RunJob", EmitFn], Coroutine[Any, Any, dict[str, Any]]]

INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>B16 Dashboard</title>
</head>
<body>
  <h2>B16 Load &amp; Fuzz Dashboard</h2>
  <form id="login-form">
    <input id="username" placeholder="username" value="admin" required />
    <input id="password" type="password" placeholder="password" required />
    <button type="submit">Login</button>
  </form>
  <div id="auth-status"></div>
  <hr />
  <form id="run-form">
    <select id="mode">
      <option value="load">load</option>
      <option value="ramp">ramp</option>
      <option value="udp">udp</option>
      <option value="fuzz">fuzz</option>
    </select>
    <input id="host" value="127.0.0.1" />
    <input id="port" type="number" value="8443" />
    <button type="submit">Start Run</button>
  </form>
  <pre id="events"></pre>
  <script>
    let token = "";
    const eventsEl = document.getElementById("events");
    const log = (obj) => { eventsEl.textContent += JSON.stringify(obj) + "\\n"; };

    document.getElementById("login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          username: document.getElementById("username").value,
          password: document.getElementById("password").value,
        }),
      });
      const data = await res.json();
      if (res.ok) {
        token = data.access_token;
        document.getElementById("auth-status").textContent = "Logged in";
      } else {
        document.getElementById("auth-status").textContent = data.detail || "Login failed";
      }
    });

    document.getElementById("run-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const headers = {"Content-Type": "application/json"};
      if (token) headers["Authorization"] = "Bearer " + token;
      const res = await fetch("/api/runs", {
        method: "POST",
        headers,
        body: JSON.stringify({
          mode: document.getElementById("mode").value,
          host: document.getElementById("host").value,
          port: Number(document.getElementById("port").value),
        }),
      });
      const created = await res.json();
      log(created);
      if (!res.ok) return;
      const proto = location.protocol === "https:" ? "wss:" : "ws:";
      const ws = new WebSocket(`${proto}//${location.host}/ws/runs/${created.run_id}`);
      ws.onmessage = (ev) => log(JSON.parse(ev.data));
    });
  </script>
</body>
</html>
"""


class LoginRequest(BaseModel):
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)


class CreateRunRequest(BaseModel):
    mode: RunMode
    host: str = "127.0.0.1"
    port: int = Field(default=8443, ge=1, le=65535)
    clients: int = Field(default=50, ge=1, le=5000)
    steps: list[int] = Field(default_factory=lambda: [50, 100, 200])
    packets: int = Field(default=200, ge=1, le=100000)


@dataclass
class RunJob:
    run_id: str
    mode: RunMode
    params: dict[str, Any]
    status: str = "queued"
    progress: int = 0
    result: dict[str, Any] | None = None
    error: str | None = None
    subscribers: list[WebSocket] = field(default_factory=list)


def create_app(
    runner: RunnerFn | None = None,
    auth_validator: Callable[[str, str], bool] | None = None,
    require_auth: bool = False,
) -> FastAPI:
    app = FastAPI(title="B16 Load & Fuzz Dashboard")
    jobs: dict[str, RunJob] = {}
    tokens: dict[str, str] = {}

    demo_user = os.getenv("DEMO_USER", "admin")
    demo_pass = os.getenv("DEMO_PASSWORD", "")

    def default_auth(username: str, password: str) -> bool:
        if auth_validator is not None:
            return auth_validator(username, password)
        return bool(demo_pass) and username == demo_user and password == demo_pass

    def verify_bearer(authorization: str | None = Header(default=None)) -> str | None:
        if not require_auth:
            return None
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Missing bearer token")
        token = authorization.removeprefix("Bearer ").strip()
        if token not in tokens:
            raise HTTPException(status_code=401, detail="Invalid token")
        return tokens[token]

    async def broadcast(job: RunJob, event: dict[str, Any]) -> None:
        stale: list[WebSocket] = []
        for ws in list(job.subscribers):
            try:
                await ws.send_json(event)
            except Exception:
                stale.append(ws)
        for ws in stale:
            if ws in job.subscribers:
                job.subscribers.remove(ws)

    async def default_runner(job: RunJob, emit: EmitFn) -> dict[str, Any]:
        await emit({"run_id": job.run_id, "status": "running", "progress": 50, "mode": job.mode})
        await asyncio.sleep(0.01)
        return {"mode": job.mode, "status": "ok", "params": job.params}

    active_runner = runner or default_runner

    async def execute_job(job: RunJob) -> None:
        job.status = "running"
        await broadcast(job, {"run_id": job.run_id, "status": "running", "progress": 10})
        try:
            async def emit(payload: dict[str, Any]) -> None:
                if "progress" in payload:
                    job.progress = int(payload["progress"])
                await broadcast(job, payload)

            result = await active_runner(job, emit)
            job.result = result
            job.progress = 100
            job.status = "completed"
            await broadcast(job, {"run_id": job.run_id, "status": "completed", "progress": 100, "result": result})
        except Exception as exc:
            job.error = str(exc)
            job.status = "failed"
            await broadcast(job, {"run_id": job.run_id, "status": "failed", "error": job.error})

    @app.get("/", response_class=HTMLResponse)
    async def index() -> str:
        return INDEX_HTML

    @app.post("/api/auth/login")
    async def login(req: LoginRequest) -> dict[str, str]:
        if not default_auth(req.username, req.password):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        token = uuid.uuid4().hex
        tokens[token] = req.username
        return {"access_token": token, "token_type": "bearer"}

    @app.post("/api/runs", status_code=202)
    async def create_run(req: CreateRunRequest, _user: str | None = Depends(verify_bearer)) -> dict[str, Any]:
        run_id = uuid.uuid4().hex[:12]
        job = RunJob(run_id=run_id, mode=req.mode, params=req.model_dump())
        jobs[run_id] = job
        asyncio.create_task(execute_job(job))
        return {"run_id": run_id, "status": job.status}

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str, _user: str | None = Depends(verify_bearer)) -> dict[str, Any]:
        job = jobs.get(run_id)
        if not job:
            raise HTTPException(status_code=404, detail="Run not found")
        return {
            "run_id": job.run_id,
            "mode": job.mode,
            "status": job.status,
            "progress": job.progress,
            "result": job.result,
            "error": job.error,
        }

    @app.websocket("/ws/runs/{run_id}")
    async def ws_run(websocket: WebSocket, run_id: str) -> None:
        job = jobs.get(run_id)
        if not job:
            await websocket.close(code=4404)
            return
        await websocket.accept()
        job.subscribers.append(websocket)
        await websocket.send_json({"run_id": job.run_id, "status": job.status, "progress": job.progress})
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            if websocket in job.subscribers:
                job.subscribers.remove(websocket)

    return app


app = create_app()