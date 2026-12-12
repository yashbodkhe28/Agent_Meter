# AgentMeter web app

A web front end and HTTP API for the AgentMeter harness. It has four pages:

- **Overview**: what AgentMeter is, the problem it solves, and the headline results.
- **Workspace**: a chat-style agent screen plus a run inspector. It has three modes:
  - *Replay* plays back real recorded benchmark runs (gpt-5-mini) with their real costs. It is free and calls no model.
  - *Demo* runs a scripted agent through the full harness. Costs are simulated.
  - *Live* runs gpt-5-mini on a preset task or on your own task. It has a hard budget cap per agent and can run the plain agent side by side.
- **Results**: the benchmark numbers, read from the benchmark database.
- **API**: endpoint docs. Interactive docs are at `/api/docs`.

The harness in `agentmeter/` is imported read-only. The web app keeps its own database and workspaces in `web/data/`.

## Run locally

From the repo root, with the harness's `.env` in place (it holds `OPENAI_API_KEY`):

```powershell
pip install --isolated -r web/requirements.txt
```

```powershell
python -m uvicorn web.server:app --port 8000
```

Open http://localhost:8000.

To refresh the Results page and the replays after new benchmark batches finish:

```powershell
python web/export_results.py
```

## Safety and spend controls

| control | default | env var |
| --- | --- | --- |
| hard cap per agent per run | $0.05 (slider, max $0.10) | `AGENTMETER_WEB_MAX_RUN_BUDGET_USD`, never above `AGENTMETER_RUN_BUDGET_USD` |
| daily model budget for the whole server | $0.50 | `AGENTMETER_WEB_DAILY_BUDGET_USD` |
| live runs per hour per IP | 4 | `AGENTMETER_WEB_REAL_RUNS_PER_HOUR` |
| live runs at once | 2 | `AGENTMETER_WEB_MAX_CONCURRENT` |
| demo runs per hour per IP | 40 | `AGENTMETER_WEB_MOCK_RUNS_PER_HOUR` |
| access code for live runs on the owner's key | none | `AGENTMETER_WEB_ACCESS_CODE` |

**Chat (`#/chat`, `POST /api/chat`, code in `web/chat.py`).** Each question gets two real answers at the same time. *Normal* sends the whole conversation to the strong model. *With AgentMeter* uses the same strong model by default, so the comparison is like for like: it shortens older messages and nudges the model when a question is repeated, so the first answers in a chat cost about the same. With "AgentMeter picks" (`"model": "auto"`) it also starts short, plain questions on the cheap model, shortens older messages, has a second cheap call check a cheap answer, and answers again on the strong model if the check fails or the question is a repeat. All of its calls are in the cost shown. Coding, maths and long questions go to the strong model on both sides, so those cost about the same. The check is a model's opinion, and chat savings have not been benchmarked. Free questions: 20 per address per day (`AGENTMETER_WEB_FREE_CHATS_PER_IP_DAY`), inside the same daily budget as live runs. Questions and answers are not stored on the server; only each call's cost is.

**Models.** The benchmarks used `gpt-5-mini` and `gpt-5-nano`. OpenAI shut both down on 2026-12-11, so chat and live runs use its named replacements, `gpt-6.1-terra` and `gpt-6-luna` (`AGENTMETER_WEB_MODEL`, `AGENTMETER_WEB_CHEAP_MODEL`). The harness command line still defaults to the old names.

**The daily budget is kept in `web/data/web.db`.** Render's free plan wipes that file whenever the service restarts or wakes from sleep, so there the count starts again and a day's total can pass the cap. Set a monthly limit on the key in the OpenAI dashboard: that is the limit that always holds.

**Who pays for a live run.** Replay and Demo are free for everyone. A live run is paid in one of these ways:

1. **A free run on the owner's key**, for anyone, while it lasts: `AGENTMETER_WEB_FREE_RUNS_PER_IP_DAY` runs per address per day (default 2), at most `AGENTMETER_WEB_FREE_RUN_CAP_USD` per agent (default $0.03). Before a run starts, the server reserves its worst case against `AGENTMETER_WEB_DAILY_BUDGET_USD`, so running several at once cannot pass it. When it is used up, the page asks for the visitor's own key. Turn this off with `AGENTMETER_WEB_FREE_LIVE=0`, or by setting an access code.
2. **The visitor's own OpenAI key.** Checked with OpenAI for free (`GET /v1/models`), passed to the model calls of that run only, held in memory and dropped when the run ends. Never written to the database, a log, the environment or the agent's shell; error messages are scrubbed of it. Does not count against the daily budget.
3. **An access code** that the owner gives out (`AGENTMETER_WEB_ACCESS_CODE`), on the owner's key under the daily budget. Setting a code replaces the free runs.

**How the owner's key is kept away from the agent.**
- At start-up the server reads every secret, then deletes it from its environment, so nothing it starts (the agent's shell, tests, git, a git hook the agent writes) inherits it. The key is passed to each model call directly.
- In the Docker image the server runs as root and every agent command runs as a separate `agent` user. That user cannot read the server's environment or memory (`/proc`), the database, or the data folder. Tested with a hostile-agent script: reading every process environment, process memory, the database, the whole disk, sudo/su, and a git hook all came back empty.
- Set a monthly usage limit on the key in the OpenAI dashboard as a last line of defence, and rotate it after the review.

**What works where.**

| feature | deployed (Render) | local |
| --- | --- | --- |
| Home, Results, Developers pages | yes | yes |
| Replay of recorded runs | yes | yes |
| Demo (simulated, free) | yes | yes |
| Live runs with AgentMeter's own agent | yes | yes |
| OpenHands | recorded results only | live A/B through `bench/` (needs Docker Desktop) |
| Benchmarks (`bench/`) | no, results are shown | yes |

The agent-user isolation only applies in the Docker image (Linux). Run locally on Windows, the agent's commands run as you.

- API keys are removed from the agent's shell environment. Any key-shaped text is redacted from everything sent to the browser.
- The budget cap is enforced by wrapping the model clients. A run stops before its next model call once it reaches the cap.
- **Remaining risk.** Isolation rests on Linux user permissions inside one container. A kernel or container escape would defeat it. A low-limit key you can delete keeps the worst case small.

## Deploy on Render (free)

Render's free web service costs $0. It sleeps after 15 minutes without traffic, and the next visit takes about a minute to wake it. Its disk is wiped on restart, which is fine here: recorded replays and results ship with the code. Only live-run history is lost.

1. Push the repo to GitHub. A private repo works.
2. On https://render.com, sign in with GitHub and choose **New → Web Service**. Pick the repo.
3. Settings:
   - Language: **Docker**
   - Dockerfile path: `web/Dockerfile`
   - Docker build context directory: `.` (the repo root)
   - Instance type: **Free**
4. Environment variables:
   - `OPENAI_API_KEY`: a new key with a monthly usage limit, used for the free runs. Leave it out to accept only visitors' own keys.
   - Optional: `AGENTMETER_WEB_ACCESS_CODE`, if you prefer a password over free runs for everyone.
   - `AGENTMETER_RUN_BUDGET_USD` = `0.10`
   - `AGENTMETER_WEB_DAILY_BUDGET_USD` = `0.50`
5. Click **Create Web Service**. The first build takes a few minutes. The site is then at `https://<name>.onrender.com`.

Cost: $0 for hosting. Runs with a visitor's key cost you nothing. Free runs cost about $0.01 of your OpenAI credit each, and the daily budget caps that at $0.50 a day.

Test the image locally first:

```powershell
docker build -f web/Dockerfile -t agentmeter-web .
```

```powershell
docker run --rm -p 8000:8000 --env-file .env -e AGENTMETER_WEB_ACCESS_CODE=demo agentmeter-web
```
