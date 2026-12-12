"""AgentMeter web app: landing page, live agent runs, results, and an HTTP API.

Run locally (from the repo root):
    python -m uvicorn web.server:app --port 8000
Then open http://localhost:8000
"""
import asyncio
import hmac
import json
import os
import sys
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agentmeter.cli import load_dotenv  # noqa: E402

load_dotenv()  # reads OPENAI_API_KEY and the spend caps from .env (never sent to the browser)

import json  # noqa: E402
import threading  # noqa: E402
import re  # noqa: E402
import urllib.error  # noqa: E402
import urllib.request  # noqa: E402

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from web import chat, runner  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"


def env_float(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


# Limits. The per-run cap can never be above the harness's own cap in .env.
HARNESS_RUN_CAP = env_float("AGENTMETER_RUN_BUDGET_USD", 0.10) or 0.10
MAX_RUN_BUDGET = min(env_float("AGENTMETER_WEB_MAX_RUN_BUDGET_USD", 0.10), HARNESS_RUN_CAP)
DAILY_BUDGET = env_float("AGENTMETER_WEB_DAILY_BUDGET_USD", 0.50)
MAX_CONCURRENT_REAL = int(env_float("AGENTMETER_WEB_MAX_CONCURRENT", 2))
REAL_PER_HOUR = int(env_float("AGENTMETER_WEB_REAL_RUNS_PER_HOUR", 4))
MOCK_PER_HOUR = int(env_float("AGENTMETER_WEB_MOCK_RUNS_PER_HOUR", 40))
MOCK_BUDGET = 0.30  # simulated dollars
# The runner has already taken every secret out of os.environ (see runner.SECRETS).
ACCESS_CODE = runner.SECRETS.get("AGENTMETER_WEB_ACCESS_CODE", "")
HAS_KEY = bool(runner.SERVER_KEY)
# Free live runs on the owner's key, for everyone, until the daily budget is reserved or used.
# Set AGENTMETER_WEB_FREE_LIVE=0 to turn this off (then the owner's key needs the access code).
FREE_LIVE = os.environ.get("AGENTMETER_WEB_FREE_LIVE", "1") != "0" and not ACCESS_CODE
FREE_RUN_CAP = min(env_float("AGENTMETER_WEB_FREE_RUN_CAP_USD", 0.03), MAX_RUN_BUDGET)  # per agent
FREE_PER_IP_DAY = int(env_float("AGENTMETER_WEB_FREE_RUNS_PER_IP_DAY", 2))
FREE_CHAT_PER_IP_DAY = int(env_float("AGENTMETER_WEB_FREE_CHATS_PER_IP_DAY", 20))
CHAT_PER_HOUR = int(env_float("AGENTMETER_WEB_CHATS_PER_HOUR", 60))
MAX_CONCURRENT_CHAT = int(env_float("AGENTMETER_WEB_MAX_CONCURRENT_CHATS", 6))

app = FastAPI(title="AgentMeter API", version="1.0",
              description="Run a coding agent under AgentMeter: metered steps, loop guard, "
                          "anti-cheat checks and a hard budget cap.",
              docs_url="/api/docs", redoc_url=None)

runner.init_db()

# ---- rate limiting (in memory, per client IP) --------------------------------
_hits = defaultdict(deque)


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else "") or (request.client.host if request.client else "?")


def rate_limited(key: str, limit: int, window: float = 3600) -> bool:
    q, now = _hits[key], time.time()
    while q and q[0] < now - window:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


@app.middleware("http")
async def light_limits(request: Request, call_next):
    # Read endpoints: at most 240 requests per minute per IP.
    if request.url.path.startswith("/api/") and rate_limited("any:" + client_ip(request), 240, 60):
        return JSONResponse({"detail": "Too many requests. Slow down a little."}, status_code=429)
    return await call_next(request)


# ---- API ----------------------------------------------------------------------

class RunRequest(BaseModel):
    task_id: str | None = Field(None, description="A preset task id from GET /api/tasks")
    prompt: str | None = Field(None, max_length=2000, description="A free-form coding task (instead of task_id)")
    mode: str = Field("mock", description="'real' runs the real model (costs money); "
                                          "'mock' replays a scripted agent with simulated costs (free)")
    compare: bool = Field(True, description="Also run the plain agent (no AgentMeter) on the same task")
    budget_usd: float = Field(0.05, gt=0, description="Hard cap per agent, in USD")
    access_code: str | None = Field(None, description="Use the server's own key (needs the code the owner gave you)")
    api_key: str | None = Field(None, max_length=300, description=(
        "Your own OpenAI key, for mode 'real'. Used only for this run, held in memory, never stored, "
        "logged or sent back. You pay OpenAI for the calls, at most budget_usd per agent."))


KEY_SHAPE = re.compile(r"sk-[A-Za-z0-9_\-]{20,250}")


def check_openai_key(key: str):
    """Free check (lists models, no tokens used). Raises HTTPException with a plain reason."""
    req = urllib.request.Request("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            ids = {m.get("id") for m in json.load(r).get("data", [])}
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise HTTPException(401, "OpenAI did not accept that key. Check that you copied all of it.")
        if e.code == 429:
            raise HTTPException(402, "OpenAI says this key has no credit left or is rate limited.")
        raise HTTPException(502, f"OpenAI answered {e.code} when checking the key. Try again.")
    except Exception:
        raise HTTPException(502, "Could not reach OpenAI to check the key. Try again.")
    if ids and runner.REAL_MODEL not in ids:
        raise HTTPException(403, f"This key cannot use {runner.REAL_MODEL}.")


def need_own_key(message: str):
    # 402 with a code the page uses to switch to "use your own key".
    return HTTPException(402, {"code": "need_own_key", "message": message})


_START = threading.Lock()  # owner-key runs: check the budget and register the run as one step


def owner_left() -> float:
    """What is left of today's owner budget after spent and in-flight worst cases."""
    return max(0.0, DAILY_BUDGET - runner.spent_today_real() - runner.reserved_owner_usd())


def free_runs_left(ip: str) -> int:
    q, now = _hits["free:" + ip], time.time()
    return max(0, FREE_PER_IP_DAY - sum(1 for t in q if t >= now - 86400))


def free_chats_left(ip: str) -> int:
    q, now = _hits["freechat:" + ip], time.time()
    return max(0, FREE_CHAT_PER_IP_DAY - sum(1 for t in q if t >= now - 86400))


def is_local(request: Request) -> bool:
    # Behind a host's proxy the address comes from x-forwarded-for, so a deployed copy is never "local".
    return not request.headers.get("x-forwarded-for") and request.client is not None \
        and request.client.host in ("127.0.0.1", "::1", "localhost")


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI echoes the rejected input by default; that could send a key back. Report only where and why.
    return JSONResponse({"detail": [{"loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]},
                        status_code=422)


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/config")
def config(request: Request):
    """What the server allows. Never contains secrets."""
    return {"real_model": runner.REAL_MODEL, "real_available": True, "server_key_available": HAS_KEY,
            "access_code_required": bool(ACCESS_CODE), "access_code_enabled": bool(ACCESS_CODE) and HAS_KEY,
            "max_run_budget_usd": MAX_RUN_BUDGET, "daily_budget_usd": DAILY_BUDGET,
            "real_runs_per_hour": REAL_PER_HOUR, "max_concurrent_real": MAX_CONCURRENT_REAL,
            "byok": True,
            # The server's own key: with an access code, or with none when no code is set and you
            # are on the machine itself (never for a deployed copy).
            "chat_strong": chat.STRONG, "chat_cheap": chat.CHEAP, "chat_worst_usd": chat.WORST_USD,
            "chat_free_per_day": FREE_CHAT_PER_IP_DAY,
            "chat_free_left": free_chats_left(client_ip(request)) if FREE_LIVE and HAS_KEY else 0,
            "free_live": FREE_LIVE and HAS_KEY, "free_run_cap_usd": FREE_RUN_CAP,
            "free_left_usd": round(owner_left(), 4) if HAS_KEY else 0,
            "free_runs_left": free_runs_left(client_ip(request)) if FREE_LIVE and HAS_KEY else 0,
            "mock_budget_usd": MOCK_BUDGET, "max_prompt_chars": 2000}


@app.get("/api/tasks")
def tasks():
    return runner.preset_tasks()


class ForecastRequest(BaseModel):
    prompt: str | None = Field(None, max_length=2000)
    task_id: str | None = None
    mode: str = "real"


@app.post("/api/forecast")
def forecast(body: ForecastRequest):
    """Cost and failure-risk estimate for the metered agent, from similar finished runs.
    Free: no model is called. Returns method 'no_data' when there is not enough history."""
    presets = {t["id"]: t for t in runner.preset_tasks()}
    prompt = presets[body.task_id]["prompt"] if body.task_id in presets else (body.prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "Give a prompt or a task_id.")
    return runner.forecast_for(prompt, mock=body.mode == "mock")


@app.get("/api/results")
def results():
    return FileResponse(STATIC / "results.json")


class ChatTurn(BaseModel):
    q: str = Field(max_length=4000)
    agentmeter: str | None = Field(None, max_length=20000)
    baseline: str | None = Field(None, max_length=20000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000, description="The question")
    history: list[ChatTurn] = Field(default_factory=list, max_length=60,
                                    description="Earlier questions, each with the answer either side gave")
    compare: bool = Field(True, description="Also send the question to the model without AgentMeter")
    model: Literal["same", "auto"] = Field("same", description="same: both sides use the same model. "
                                           "auto: AgentMeter may start on a cheaper one")
    access_code: str | None = None
    api_key: str | None = Field(None, max_length=300, description="Your own OpenAI key. Used for this question only.")


@app.post("/api/chat")
def chat_stream(body: ChatRequest, request: Request):
    """Answers a question twice, with and without AgentMeter, as a text/event-stream.
    Events: start, note, delta, checking, restart, done, error (each with `side`), then end."""
    ip, message = client_ip(request), body.message.strip()
    key = (body.api_key or "").strip() or None
    if not message:
        raise HTTPException(400, "Type a question first.")
    if key and not KEY_SHAPE.fullmatch(key):
        raise HTTPException(400, "That does not look like an OpenAI key. It starts with sk-.")
    with _START:  # check the budget and reserve this question's worst case as one step
        free = False
        if not key:
            if not HAS_KEY:
                raise need_own_key("Chat here needs your own OpenAI key.")
            code_ok = bool(ACCESS_CODE) and hmac.compare_digest((body.access_code or "").encode(),
                                                                ACCESS_CODE.encode())
            if not (code_ok or FREE_LIVE):
                raise need_own_key("Chat needs your own OpenAI key, or an access code from the owner.")
            free = not code_ok
            if free and free_chats_left(ip) <= 0:
                raise need_own_key(f"You have used your {FREE_CHAT_PER_IP_DAY} free questions for today. "
                                   "Add your own OpenAI key to keep going.")
            if chat.WORST_USD > owner_left():
                raise need_own_key("Today's free budget is used up. Add your own OpenAI key to keep going.")
        if runner.CHATS["active"] >= MAX_CONCURRENT_CHAT:
            raise HTTPException(429, "Other questions are being answered. Try again in a few seconds.")
        if rate_limited("chat:" + ip, CHAT_PER_HOUR):
            raise HTTPException(429, f"Limit is {CHAT_PER_HOUR} questions per hour per address.")
        if free:
            rate_limited("freechat:" + ip, 10**6, 86400)  # count this free question
        runner.reserve_chat(chat.WORST_USD, byok=bool(key))
    events = chat.answer(message, [t.model_dump() for t in body.history], body.compare, key, body.model)
    return StreamingResponse((f"data: {json.dumps(e)}\n\n" for e in events), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/runs", status_code=201)
def create_run(body: RunRequest, request: Request):
    try:
        return _create_run(body, request, locked_box := [])
    finally:
        if locked_box and locked_box[0]:
            _START.release()


def _create_run(body: RunRequest, request: Request, locked_box: list):
    ip = client_ip(request)
    key = None
    presets = {t["id"]: t for t in runner.preset_tasks()}
    if bool(body.task_id) == bool(body.prompt and body.prompt.strip()):
        raise HTTPException(400, "Give exactly one of task_id or prompt.")
    if body.task_id and body.task_id not in presets:
        raise HTTPException(404, f"Unknown task_id. See GET /api/tasks.")
    if body.mode not in ("real", "mock"):
        raise HTTPException(400, "mode must be 'real' or 'mock'.")
    if body.mode == "mock":
        if body.prompt:
            raise HTTPException(400, "Free-form tasks need mode 'real'; the mock only replays scripted presets.")
        if not presets[body.task_id]["mock"]:
            raise HTTPException(400, "This preset has no scripted mock run. Use mode 'real'.")
        if rate_limited("mock:" + ip, MOCK_PER_HOUR):
            raise HTTPException(429, "Too many demo runs from your address this hour.")
    else:
        key = (body.api_key or "").strip() or None
        if not key:
            _START.acquire()
            locked_box.append(True)
        if key:
            if not KEY_SHAPE.fullmatch(key):
                raise HTTPException(400, "That does not look like an OpenAI key. It starts with sk-.")
        else:
            # The owner's key: a free run for anyone (FREE_LIVE), or with the access code.
            if not HAS_KEY:
                raise need_own_key("Live runs here need your own OpenAI key.")
            code_ok = bool(ACCESS_CODE) and hmac.compare_digest((body.access_code or "").encode(),
                                                                ACCESS_CODE.encode())
            if not (code_ok or FREE_LIVE):
                raise HTTPException(403, "Live runs need your own OpenAI key, or an access code from the owner.")
            if not code_ok:
                body.budget_usd = min(body.budget_usd, FREE_RUN_CAP)
                if free_runs_left(ip) <= 0:
                    raise need_own_key(f"You have used your {FREE_PER_IP_DAY} free live runs "
                                                        "for today. Add your own OpenAI key to keep going.")
            worst = round(min(body.budget_usd, MAX_RUN_BUDGET), 4) * (2 if body.compare else 1)
            if worst > owner_left():
                raise need_own_key("Today's free live budget is used up. "
                                                    "Add your own OpenAI key to keep going.")
        if runner.active_real_jobs() >= MAX_CONCURRENT_REAL:
            raise HTTPException(429, "Other live runs are in progress. Try again in a minute.")
        if rate_limited("real:" + ip, REAL_PER_HOUR):
            raise HTTPException(429, f"Limit is {REAL_PER_HOUR} live runs per hour per address.")
        if key:
            check_openai_key(key)
        elif not (ACCESS_CODE and body.access_code):
            rate_limited("free:" + ip, 10**6, 86400)  # count this free run against the address
    # Mock costs are simulated (nothing is spent), so the demo gets room to show the whole mechanism.
    budget = MOCK_BUDGET if body.mode == "mock" else round(min(body.budget_usd, MAX_RUN_BUDGET), 4)
    job_id = runner.start_job(ip=ip, task_id=body.task_id, custom_text=(body.prompt or "").strip() or None,
                              mode=body.mode, compare=body.compare, budget=budget,
                              api_key=key if body.mode == "real" else None)
    return {"run_id": job_id, "budget_usd": budget, "status_url": f"/api/runs/{job_id}",
            "events_url": f"/api/runs/{job_id}/events"}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    state = runner.job_state(run_id)
    if not state:
        raise HTTPException(404, "No such run.")
    return state


@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str):
    if not runner.cancel_job(run_id):
        raise HTTPException(404, "No such active run.")
    return {"cancelled": True}


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str):
    """Server-sent events: one `step` event per agent step, `intervention` events,
    `arm_done` when an agent finishes, and `done` with the final state."""
    if not runner.job_state(run_id):
        raise HTTPException(404, "No such run.")

    async def gen():
        since, seen_iv, done_arms = {}, defaultdict(int), set()
        deadline = time.time() + 1800
        while time.time() < deadline:
            state = await asyncio.to_thread(runner.job_state, run_id, since)
            for arm, a in state["arms"].items():
                for s in a["steps"]:
                    yield f"event: step\ndata: {json.dumps({'arm': arm, 'cost_total': a['cost'], **s})}\n\n"
                    since[arm] = s["step"]
                for iv in a["interventions"][seen_iv[arm]:]:
                    yield f"event: intervention\ndata: {json.dumps({'arm': arm, **iv})}\n\n"
                seen_iv[arm] = len(a["interventions"])
                if a["status"] != "running" and arm not in done_arms:
                    done_arms.add(arm)
                    summary = {k: v for k, v in a.items() if k not in ("steps", "interventions")}
                    yield f"event: arm_done\ndata: {json.dumps({'arm': arm, **summary})}\n\n"
            if state["status"] != "running":
                full = await asyncio.to_thread(runner.job_state, run_id)
                yield f"event: done\ndata: {json.dumps(full)}\n\n"
                return
            yield ": keep-alive\n\n"
            await asyncio.sleep(0.6)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---- frontend -----------------------------------------------------------------

app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    # no-cache: the page names versioned assets, so a stale copy would load an old app.js
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
