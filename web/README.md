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

**Who pays for a live run.** Replay and Demo are free for everyone. A live run is paid in one of three ways:

1. **The visitor's own OpenAI key** (always offered). The key is checked with OpenAI for free (`GET /v1/models`), passed to the model calls of that run only, held in memory and dropped when the run ends. It is never written to the database, a log, the environment or the agent's shell, and error messages are scrubbed of it. These runs do not count against the daily budget.
2. **An access code** that the owner gives out. The run uses the owner's key and counts against the daily budget. Offered only when `AGENTMETER_WEB_ACCESS_CODE` and `OPENAI_API_KEY` are both set.
3. **The owner's key with no code**, only when no code is set and the request comes from the machine itself (`127.0.0.1`, no proxy header). A deployed copy never offers this.

- API keys are removed from the agent's shell environment. Any key-shaped text is redacted from everything sent to the browser.
- The budget cap is enforced by wrapping the model clients. A run stops before its next model call once it reaches the cap.
- **Known risk.** In live mode the agent runs shell commands inside the container. A hostile task could still try to read the server process's environment (the owner's key) or, while a run is active, its memory (a visitor's key), and send it somewhere. To be safest, deploy with no `OPENAI_API_KEY` at all, so the only keys are visitors' own. Visitors are told to use a key with a low limit and delete it afterwards. If you do set your key, keep it behind the access code, give it a low monthly limit, and rotate it after the review period.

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
   - Nothing is needed for visitors to run live with their own key.
   - Optional, to let invited reviewers run on your key: `OPENAI_API_KEY` (a new key with a low monthly limit) and `AGENTMETER_WEB_ACCESS_CODE` (a password you give them). Set both or neither.
   - `AGENTMETER_RUN_BUDGET_USD` = `0.10`
   - `AGENTMETER_WEB_DAILY_BUDGET_USD` = `0.50`
5. Click **Create Web Service**. The first build takes a few minutes. The site is then at `https://<name>.onrender.com`.

Cost: $0 for hosting. Runs with a visitor's key cost you nothing. Runs with the access code cost about $0.01 to $0.02 of your OpenAI credit per agent, and the daily cap limits that to $0.50 a day.

Test the image locally first:

```powershell
docker build -f web/Dockerfile -t agentmeter-web .
```

```powershell
docker run --rm -p 8000:8000 --env-file .env -e AGENTMETER_WEB_ACCESS_CODE=demo agentmeter-web
```
