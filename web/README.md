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
| access code for live runs | none (open) | `AGENTMETER_WEB_ACCESS_CODE` (**set this when deployed**) |

- API keys are removed from the agent's shell environment. Any key-shaped text is redacted from everything sent to the browser.
- The budget cap is enforced by wrapping the model clients. A run stops before its next model call once it reaches the cap.
- **Known risk.** In live mode the agent runs shell commands inside the container. A hostile task could still try to read the server process's environment, which contains the API key, and send it somewhere. Keep live mode behind the access code, use an OpenAI key with a low monthly limit, and rotate the key after the review period.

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
   - `OPENAI_API_KEY`: your key. Prefer a new key with a low monthly limit.
   - `AGENTMETER_WEB_ACCESS_CODE`: a password you give to reviewers for live runs.
   - `AGENTMETER_RUN_BUDGET_USD` = `0.10`
   - `AGENTMETER_WEB_DAILY_BUDGET_USD` = `0.50`
5. Click **Create Web Service**. The first build takes a few minutes. The site is then at `https://<name>.onrender.com`.

Cost: $0 for hosting. Each live run costs about $0.01 to $0.02 of OpenAI credit per agent, and the daily cap limits the total to $0.50 a day.

Test the image locally first:

```powershell
docker build -f web/Dockerfile -t agentmeter-web .
```

```powershell
docker run --rm -p 8000:8000 --env-file .env -e AGENTMETER_WEB_ACCESS_CODE=demo agentmeter-web
```
