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

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agentmeter.cli import load_dotenv  # noqa: E402

load_dotenv()  # reads OPENAI_API_KEY and the spend caps from .env (never sent to the browser)

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from web import runner  # noqa: E402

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
ACCESS_CODE = os.environ.get("AGENTMETER_WEB_ACCESS_CODE", "")
HAS_KEY = bool(os.environ.get("OPENAI_API_KEY"))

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
    access_code: str | None = Field(None, description="Needed for real-model runs when the server sets one")


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/config")
def config():
    """What the server allows. Never contains secrets."""
    return {"real_model": runner.REAL_MODEL, "real_available": HAS_KEY,
            "access_code_required": bool(ACCESS_CODE),
            "max_run_budget_usd": MAX_RUN_BUDGET, "daily_budget_usd": DAILY_BUDGET,
            "real_runs_per_hour": REAL_PER_HOUR, "max_concurrent_real": MAX_CONCURRENT_REAL,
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


@app.post("/api/runs", status_code=201)
def create_run(body: RunRequest, request: Request):
    ip = client_ip(request)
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
        if not HAS_KEY:
            raise HTTPException(503, "This server has no model API key, so only mock runs work.")
        if ACCESS_CODE and not hmac.compare_digest((body.access_code or "").encode(), ACCESS_CODE.encode()):
            raise HTTPException(403, "Real-model runs need an access code on this server.")
        if runner.active_real_jobs() >= MAX_CONCURRENT_REAL:
            raise HTTPException(429, "Other real runs are in progress. Try again in a minute.")
        if runner.spent_today_real() >= DAILY_BUDGET:
            raise HTTPException(429, f"The server's daily model budget (${DAILY_BUDGET:.2f}) is used up.")
        if rate_limited("real:" + ip, REAL_PER_HOUR):
            raise HTTPException(429, f"Limit is {REAL_PER_HOUR} real runs per hour per address.")
    # Mock costs are simulated (nothing is spent), so the demo gets room to show the whole mechanism.
    budget = MOCK_BUDGET if body.mode == "mock" else round(min(body.budget_usd, MAX_RUN_BUDGET), 4)
    job_id = runner.start_job(ip=ip, task_id=body.task_id, custom_text=(body.prompt or "").strip() or None,
                              mode=body.mode, compare=body.compare, budget=budget)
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
