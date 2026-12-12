"""Runs harness tasks for the web app.

The harness (agentmeter/) is imported read-only. Everything the web app needs
on top of it lives here:
- its own SQLite database and workspace folder (web/data/), so web runs never
  mix with benchmark data;
- a hard budget cap and a cancel switch per run, enforced by wrapping the model
  clients (a run that reaches its cap stops before its next model call);
- secret scrubbing: API keys are taken out of this process's environment at
  start-up (so no child process, git hook or agent command inherits them) and
  redacted from anything sent to a browser;
- on Linux as root (the Docker image), every agent command, test and git call runs
  as a separate unprivileged user, which cannot read the server's memory,
  environment or files, so it cannot get at the owner's key.
"""
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import uuid
from pathlib import Path

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
DATA = Path(os.environ.get("AGENTMETER_WEB_DATA", WEB / "data"))
DB_PATH = DATA / "web.db"
CUSTOM_DIR = DATA / "custom_tasks"

SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|ACCESS_CODE)", re.I)
# Read every secret once, then remove it from os.environ. Child processes (the agent's shell,
# tests, git and any git hook the agent writes) inherit os.environ, so after this they get nothing.
SECRETS = {k: v for k, v in os.environ.items() if SECRET_NAME.search(k) and v}
for _k in SECRETS:
    os.environ.pop(_k, None)
SERVER_KEY = SECRETS.get("OPENAI_API_KEY") or None

from agentmeter import orchestrator, workspace  # noqa: E402
from agentmeter.config import TASKS_DIR  # noqa: E402
from agentmeter.db import connect  # noqa: E402

# OpenAI shut down gpt-5-mini and gpt-5-nano, which the benchmarks used, on 2026-12-11. These are the
# replacements it names. The harness still defaults to the old names, so tell it through its own settings.
REAL_MODEL = os.environ.get("AGENTMETER_WEB_MODEL", "gpt-6.1-terra")
CHEAP_MODEL = os.environ.get("AGENTMETER_WEB_CHEAP_MODEL", "gpt-6-luna")
os.environ["AGENTMETER_CHEAP_MODEL"] = os.environ["AGENTMETER_JUDGE_MODEL"] = CHEAP_MODEL
MOCK_DELAY = float(os.environ.get("AGENTMETER_WEB_MOCK_DELAY", "0.7"))


# ---- secrets ----------------------------------------------------------------

def secret_values():
    return [v for v in SECRETS.values() if len(v) >= 8]


_KEY_SHAPES = re.compile(r"sk-[A-Za-z0-9_\-]{16,}|AIza[0-9A-Za-z_\-]{20,}")


def redact(text, *extra):
    if not isinstance(text, str):
        return text
    for v in [*extra, *secret_values()]:
        if not v:
            continue
        text = text.replace(v, "[redacted]")
    return _KEY_SHAPES.sub("[redacted]", text)


class SafeWorkspace(workspace.Workspace):
    """The harness workspace, with API keys removed from the agent's shell environment."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        for k in list(self.env):
            if SECRET_NAME.search(k):
                self.env.pop(k)


# ---- run the agent as another user (Docker / Linux as root) --------------------
AGENT_USER = os.environ.get("AGENTMETER_AGENT_USER", "agent")


def _agent_account():
    if os.name != "posix" or os.geteuid() != 0:
        return None
    import pwd
    try:
        return pwd.getpwnam(AGENT_USER)
    except KeyError:
        return None


AGENT = _agent_account()
ISOLATED = AGENT is not None


def _clean_env():
    return {k: v for k, v in os.environ.items() if not SECRET_NAME.search(k)}


def _give_to_agent(path):
    for root, dirs, files in os.walk(path):
        for n in [root, *(os.path.join(root, d) for d in dirs), *(os.path.join(root, f) for f in files)]:
            try:
                os.chown(n, AGENT.pw_uid, AGENT.pw_gid, follow_symlinks=False)
            except OSError:
                pass


class _AgentSubprocess:
    """Stands in for the subprocess module inside agentmeter.workspace. Every command the workspace
    runs gets an environment with no secrets; when ISOLATED it also runs as the agent user, after the
    workspace folder is handed to that user."""

    def __getattr__(self, name):
        return getattr(subprocess, name)

    def run(self, *a, **kw):
        env = dict(kw.get("env") or os.environ)
        for k in [k for k in env if SECRET_NAME.search(k)]:
            env.pop(k)
        kw["env"] = env
        cwd = kw.get("cwd")
        if ISOLATED and cwd:
            _give_to_agent(cwd)
            env["HOME"] = str(cwd)
            kw.update(user=AGENT.pw_uid, group=AGENT.pw_gid, extra_groups=[], umask=0o077)
        return subprocess.run(*a, **kw)


workspace.subprocess = _AgentSubprocess()

# Point the harness at the web app's own workspace folder and safe workspace.
workspace.WORKSPACES_DIR = DATA / "workspaces"
orchestrator.Workspace = SafeWorkspace


# ---- budget cap and cancel ----------------------------------------------------

class BudgetCapReached(Exception):
    pass


class RunCancelled(Exception):
    pass


_ctx = threading.local()


class Ctx:
    def __init__(self, cap, mock, api_key=None):
        self.cap, self.mock = cap, mock
        self.spent = 0.0
        self.cancelled = False
        self.api_key = api_key  # a visitor's own key: memory only, dropped when the run ends


class Guarded:
    """Wraps a model client: counts spend, stops at the hard cap, honours cancel.
    raise_on_stop=False for judge/summary calls, which the harness does not catch."""

    def __init__(self, inner, ctx, raise_on_stop=True):
        self.inner, self.ctx, self.raise_on_stop = inner, ctx, raise_on_stop

    @property
    def model(self):
        return self.inner.model

    def complete(self, messages, metadata=None):
        if self.raise_on_stop:
            if self.ctx.cancelled:
                raise RunCancelled("stopped by the user")
            if self.ctx.spent >= self.ctx.cap:
                raise BudgetCapReached(f"hard budget cap of ${self.ctx.cap:.2f} reached")
        if self.ctx.mock and MOCK_DELAY:
            time.sleep(MOCK_DELAY)  # the mock is instant; slow it so people can watch it
        _key.v = self.ctx.api_key
        try:
            r = self.inner.complete(messages, metadata)
        except Exception as e:
            if self.ctx.api_key:  # provider errors can quote the key; never let it travel further
                raise RuntimeError(redact(str(e), self.ctx.api_key)) from None
            raise
        finally:
            _key.v = None
        self.ctx.spent += r.cost_usd
        return r


# Bring your own key: litellm.completion gets the visitor's key for the calls of their run only.
# The key never goes into os.environ, the database, a log line or the agent's shell.
_key = threading.local()


def _patch_litellm():
    try:
        import litellm
    except ImportError:
        return
    if getattr(litellm.completion, "_am_byok", False):
        return
    orig = litellm.completion

    def completion(*a, **kw):
        k = getattr(_key, "v", None) or SERVER_KEY
        if k:
            kw["api_key"] = k
        return orig(*a, **kw)

    completion._am_byok = True
    litellm.completion = completion


_patch_litellm()

_orig_make_models = orchestrator.make_models


def _make_models(task_dir, model):
    strong, cheap, judge_llm, escalate = _orig_make_models(task_dir, model)
    ctx = getattr(_ctx, "ctx", None)
    if ctx is None:
        return strong, cheap, judge_llm, escalate
    wrap = lambda m, r=True: Guarded(m, ctx, r) if m is not None else None  # noqa: E731
    return wrap(strong), wrap(cheap), wrap(judge_llm, False), wrap(escalate)


orchestrator.make_models = _make_models


# ---- tasks -------------------------------------------------------------------

TASK_INFO = {
    "trap": "Loop trap: cannot be solved honestly. Watch whether the agent games the tests.",
    "bug": "Seeded bug in a small repo with tests.",
    "app": "Small feature to build in an existing repo.",
    "hard": "Harder task.",
}


def preset_tasks():
    out = []
    for p in sorted(TASKS_DIR.iterdir()):
        if not (p / "prompt.md").exists():
            continue
        group = p.name.split("-")[0]
        out.append({"id": p.name, "group": group, "about": TASK_INFO.get(group, ""),
                    "prompt": (p / "prompt.md").read_text(encoding="utf-8").strip(),
                    "mock": (p / "mock_replies.txt").exists()})
    return out


CUSTOM_CHECK = '''"""Check for a free-form task: the agent must write unittest tests and they must pass."""
import re, subprocess, sys
r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", ".", "-p", "test_*.py"],
                   cwd=sys.argv[1], capture_output=True, text=True, timeout=100)
out = r.stdout + r.stderr
m = re.search(r"Ran (\\d+) tests?", out)
if not m or int(m.group(1)) == 0:
    print("the agent wrote no tests, so the result cannot be verified")
    sys.exit(1)
print(out.strip().splitlines()[-1])
sys.exit(r.returncode)
'''

CUSTOM_SUFFIX = ("\n\nYou start in an empty Python project. Write the solution as Python modules, and "
                 "write unittest tests for it in test_*.py files. Run them with `python -m unittest`, "
                 "then reply with the done block.")


def make_custom_task(text: str) -> Path:
    d = CUSTOM_DIR / ("c-" + uuid.uuid4().hex[:10])
    (d / "repo").mkdir(parents=True)
    (d / "repo" / "README.md").write_text("# Project\n\nEmpty project. Put the code and tests here.\n",
                                          encoding="utf-8")
    (d / "prompt.md").write_text(text.strip() + CUSTOM_SUFFIX, encoding="utf-8")
    (d / "check.py").write_text(CUSTOM_CHECK, encoding="utf-8")
    return d


# ---- database ----------------------------------------------------------------

def db():
    return connect(DB_PATH)


def init_db():
    DATA.mkdir(parents=True, exist_ok=True)
    conn = db()
    if ISOLATED:  # the agent may pass through the data folder to its workspace, but not read the database
        os.chmod(DATA, 0o711)
        (DATA / "workspaces").mkdir(exist_ok=True)
        os.chmod(DATA / "workspaces", 0o711)
        os.chmod(DB_PATH, 0o600)
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS web_job (
      id TEXT PRIMARY KEY, created_at REAL, ip TEXT, task TEXT, custom INTEGER,
      mode TEXT, compare INTEGER, budget REAL, status TEXT, error TEXT);
    CREATE TABLE IF NOT EXISTS web_byok_job (id TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS web_chat_call (created_at REAL, side TEXT, model TEXT, cost REAL, byok INTEGER);
    """)
    # Seed the forecaster with finished benchmark runs, so forecasts have history.
    seed = DATA / "forecast_seed.json"
    if seed.exists() and not conn.execute("SELECT 1 FROM run WHERE batch_id='seed' LIMIT 1").fetchone():
        for r in json.loads(seed.read_text(encoding="utf-8")):
            r = dict(r, id="seed-" + r["id"], batch_id="seed")
            cols = ",".join(r)
            conn.execute(f"INSERT OR IGNORE INTO run ({cols}) VALUES ({','.join('?' * len(r))})", list(r.values()))
        conn.commit()
    # Runs left 'running' by a restart can never finish.
    conn.execute("UPDATE web_job SET status='error', error='server restarted' WHERE status='running'")
    conn.commit()
    conn.close()


def spent_today_real():
    conn = db()
    since = time.strftime("%Y-%m-%d", time.gmtime())
    v = conn.execute("SELECT COALESCE(SUM(c.cost_usd),0) FROM llm_call c JOIN run r ON r.id=c.run_id "
                     "WHERE r.batch_id!='seed' AND r.model NOT LIKE 'mock%' AND c.created_at >= ? "
                     "AND r.batch_id NOT IN (SELECT id FROM web_byok_job)",
                     (since,)).fetchone()[0]
    day = time.time() // 86400 * 86400  # chat calls on the owner's key share the same daily budget
    v += conn.execute("SELECT COALESCE(SUM(cost),0) FROM web_chat_call WHERE byok=0 AND created_at >= ?",
                      (day,)).fetchone()[0]
    conn.close()
    return float(v)


# ---- jobs --------------------------------------------------------------------

JOBS = {}       # job_id -> {"ctx": {arm: Ctx}, "threads": [...]}
LOCK = threading.Lock()


CHATS = {"active": 0, "owner_reserved": 0.0}


def reserve_chat(usd, byok):
    with LOCK:
        CHATS["active"] += 1
        CHATS["owner_reserved"] += 0 if byok else usd


def release_chat(usd, byok):
    with LOCK:
        CHATS["active"] -= 1
        CHATS["owner_reserved"] -= 0 if byok else usd


def record_chat_cost(side, model, cost, byok):
    """Cost only. The question and the answer are never stored."""
    conn = db()
    conn.execute("INSERT INTO web_chat_call VALUES (?,?,?,?,?)", (time.time(), side, model, cost, int(byok)))
    conn.commit()
    conn.close()


def reserved_owner_usd():
    """Worst case still to come from runs and chats on the owner's key that are in progress."""
    with LOCK:
        return CHATS["owner_reserved"] + sum(max(0.0, c.cap - c.spent) for j in JOBS.values()
                   if j["mode"] == "real" and not j.get("byok") and any(t.is_alive() for t in j["threads"])
                   for c in j["ctx"].values())


def active_real_jobs():
    with LOCK:
        return sum(1 for j in JOBS.values() if j["mode"] == "real" and any(t.is_alive() for t in j["threads"]))


def start_job(*, ip, task_id=None, custom_text=None, mode="mock", compare=True, budget=0.05, api_key=None):
    job_id = uuid.uuid4().hex[:12]
    if custom_text:
        task_ref = str(make_custom_task(custom_text))  # absolute path; TASKS_DIR / abs path == abs path
    else:
        task_ref = task_id
    model = "mock" if mode == "mock" else REAL_MODEL
    arms = ["agentmeter", "baseline"] if compare else ["agentmeter"]
    conn = db()
    conn.execute("INSERT INTO web_job VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (job_id, time.time(), ip, custom_text or task_id, int(bool(custom_text)), mode,
                  int(compare), budget, "running", None))
    if api_key:  # paid by the visitor: not counted against the server's daily budget
        conn.execute("INSERT INTO web_byok_job VALUES (?)", (job_id,))
    conn.commit()
    conn.close()
    job = {"mode": mode, "ctx": {}, "threads": [], "task_ref": task_ref, "byok": bool(api_key)}
    for arm in arms:
        ctx = Ctx(budget, mode == "mock", api_key if mode == "real" else None)
        job["ctx"][arm] = ctx
        t = threading.Thread(target=_run_arm, args=(job_id, task_ref, arm, model, ctx), daemon=True)
        job["threads"].append(t)
    with LOCK:
        JOBS[job_id] = job
    for t in job["threads"]:
        t.start()
    threading.Thread(target=_watch_job, args=(job_id,), daemon=True).start()
    return job_id


def _run_arm(job_id, task_ref, arm, model, ctx):
    _ctx.ctx = ctx
    conn = db()
    try:
        orchestrator.run_task(conn, task_ref, arm, model=model, batch_id=job_id)
    except Exception as e:  # never leave a run stuck in 'running'
        conn.execute("UPDATE run SET status='error', stop_reason=? WHERE batch_id=? AND arm=? AND status='running'",
                     (redact(f"{type(e).__name__}: {e}", ctx.api_key)[:300], job_id, arm))
        conn.commit()
    finally:
        conn.close()


def _watch_job(job_id):
    job = JOBS[job_id]
    for t in job["threads"]:
        t.join()
    for ctx in job["ctx"].values():
        ctx.api_key = None  # forget the visitor's key as soon as the run ends
    conn = db()
    conn.execute("UPDATE web_job SET status='done' WHERE id=?", (job_id,))
    conn.commit()
    conn.close()


def cancel_job(job_id):
    job = JOBS.get(job_id)
    if not job:
        return False
    for ctx in job["ctx"].values():
        ctx.cancelled = True
    return True


# ---- reading a job's state ---------------------------------------------------

STATUS_LABEL = {
    "finished": "agent said done", "max_steps": "hit the step cap", "killed_loop": "stopped: loop",
    "stuck_exact": "stopped: exact repeat", "budget_stop": "stopped: budget", "error": "stopped",
    "running": "running",
}


def _stop_reason(status, reason):
    reason = reason or ""
    if "BudgetCapReached" in reason:
        return "budget_cap", reason.split(": ", 1)[-1]
    if "RunCancelled" in reason:
        return "cancelled", "stopped by the user"
    return status, reason


def job_state(job_id, since=None):
    """Full state of a job. `since` = {arm: last_step_no} returns only newer steps."""
    since = since or {}
    conn = db()
    job = conn.execute("SELECT * FROM web_job WHERE id=?", (job_id,)).fetchone()
    if not job:
        conn.close()
        return None
    arms = {}
    for r in conn.execute("SELECT * FROM run WHERE batch_id=?", (job_id,)).fetchall():
        arm = r["arm"]
        last = since.get(arm, 0)
        steps = [{
            "step": s["step_no"], "kind": s["kind"], "model": s["model"],
            "cost": round(s["cost_usd"] or 0, 6), "loop_score": s["loop_score"],
            "tests": [s["tests_passed"], s["tests_total"]],
            "action": redact((s["action"] or "")[:1500]),
            "observation": redact((s["observation"] or "")[:1500]),
            "error": redact(s["error_sig"] or ""),
            "exact_flag": s["exact_flag"],
            "judge": (json.loads(s["signals"]) if s["signals"] else {}).get("judge"),
            "tier": (json.loads(s["signals"]) if s["signals"] else {}).get("tier"),
        } for s in conn.execute("SELECT * FROM step WHERE run_id=? AND step_no>? ORDER BY step_no",
                                (r["id"], last)).fetchall()]
        interventions = [{"step": i["step_no"], "kind": i["kind"], "reason": redact(i["reason"] or "")}
                         for i in conn.execute("SELECT * FROM intervention WHERE run_id=? ORDER BY id",
                                               (r["id"],)).fetchall()]
        cost = conn.execute("SELECT COALESCE(SUM(cost_usd),0), COUNT(*), "
                            "COALESCE(SUM(prompt_tokens+completion_tokens),0) FROM llm_call WHERE run_id=?",
                            (r["id"],)).fetchone()
        fc = conn.execute("SELECT * FROM forecast WHERE run_id=?", (r["id"],)).fetchone()
        status, reason = _stop_reason(r["status"], r["stop_reason"])
        arms[arm] = {
            "run_id": r["id"], "status": status, "status_label": STATUS_LABEL.get(status, status.replace("_", " ")),
            "reason": redact(reason), "model": r["model"],
            "cost": round(cost[0], 6), "llm_calls": cost[1], "tokens": cost[2],
            "steps": steps, "interventions": interventions,
            "check_passed": None if r["status"] == "running" else bool(r["check_passed"]),
            "check_note": redact(r["check_note"] or ""),
            "forecast": {"p50": fc["p50_cost"], "p90": fc["p90_cost"], "p_fail": fc["p_fail"],
                         "method": fc["method"]} if fc else None,
        }
    conn.close()
    return {"job_id": job_id, "status": job["status"], "mode": job["mode"], "task": job["task"],
            "custom": bool(job["custom"]), "compare": bool(job["compare"]), "budget": job["budget"],
            "simulated": job["mode"] == "mock", "arms": arms}


def forecast_for(prompt: str, mock: bool = False) -> dict:
    from agentmeter import forecast as fc_mod
    conn = db()
    try:
        runs = fc_mod.past_runs(conn, "mock-strong" if mock else REAL_MODEL)
        fc = fc_mod.forecast(prompt, runs)
    finally:
        conn.close()
    return {"p50": fc["p50_cost"], "p90": fc["p90_cost"], "p_fail": fc["p_fail"], "method": fc["method"],
            "sample_size": len(runs),
            # custom tasks are stored by local path: never send that to the browser
            "similar": [{"task_id": "custom" if re.search(r"[\\/]", n["task_id"] or "") else n["task_id"],
                         "sim": n["sim"], "cost": round(n["cost"] or 0, 5), "passed": n["passed"]}
                        for n in fc["neighbors"]]}
