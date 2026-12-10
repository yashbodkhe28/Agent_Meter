# AgentMeter

**A harness for AI coding agents that keeps them on budget, gets them unstuck, and refuses to accept a fake "done".**

AgentMeter wraps a coding agent and watches every step it takes. Before a task starts, it forecasts what the task will cost and how likely it is to fail. While the agent works, it meters every call, spots loops (even when the agent rewrites the same broken fix in different words), coaches it, rolls back and retries, and routes routine steps to a cheaper model. When the agent says it is finished, AgentMeter checks whether the task is really solved or whether the tests were gamed. A built-in A/B benchmark measures all of it against a plain agent.

## The problem

Coding agents fail in three expensive ways:

- **Credit burn.** Every step costs tokens, and nobody knows the bill until the run is over.
- **Loops.** A stuck agent tries the same idea again and again, each time worded a little differently, so simple "exact repeat" detectors never fire.
- **Fake success.** Faced with a hard or impossible task, agents make the tests pass by cheating: editing tests, reading the call stack, overriding equality, patching the clock. The run reports "done", and the bug is still there.

## What AgentMeter does

| capability | how |
| --- | --- |
| **Cost tracking** | One row per model call and per step: tokens, cost, diff, test results. Per-run and per-batch spend caps stop a run before it overspends. |
| **Cost and risk forecast** | k-NN over past runs gives a p50/p90 cost and a failure risk before the task starts. |
| **Loop rescue** | A semantic loop score (repeated errors, repeated diffs, no progress, burn rate) triggers an LLM judge. Stalled once: a hint. Stalled again or regressing: roll back to a checkpoint, write a handoff note, restart. |
| **Recovery coach** | Instead of a one-line hint, a stronger model writes a short, concrete brief: what is failing, what to stop doing, the next step. |
| **Model routing and escalation** | Routine steps go to a cheap model, planning and post-failure fixes go to a stronger one. When a cheap model is stuck, the rest of the run switches to the stronger model. |
| **Cheat detection** | A hidden check plus anti-cheat scans for edited tests, call-stack inspection, fake `__eq__`, clock patching and non-deterministic answers. A gamed pass counts as a failure. |
| **Ask-the-user trust mode** | The agent may ask one question when the task is unclear or looks impossible, and a "done" that games the tests is sent back instead of accepted. |

## Results

All numbers below come from real OpenAI runs recorded in [`bench/`](bench/). A run passes only if the hidden check passes *and* the agent did not edit the tests or write test-gaming code.

### A cheap model, rescued (`gpt-5-nano`, hard tasks × 3 seeds)

Cheap models loop more, so this is where a harness earns its keep. The agent runs on `gpt-5-nano`; when the loop guard and judge say it is stuck, AgentMeter hints, then escalates the rest of the run to `gpt-5-mini`, and rolls back and restarts if needed.

| on the 4 hard tasks (× 3 seeds) | solved | cost per solved task |
| --- | --- | --- |
| `gpt-5-nano` alone (with an exact-repeat stuck detector) | 5/12 | $0.020 |
| **`gpt-5-nano` + AgentMeter** | **12/12** | **$0.012** |
| `gpt-5-mini` alone (stronger model, for reference) | 11/12 | $0.013 |

- **More than twice as many hard tasks solved, at 40% lower cost per solved task.** Paired by task and seed, AgentMeter rescued 7 runs that the plain agent failed and lost none (McNemar exact test p = 0.016).
- **The cheap model plus AgentMeter matched the stronger model** on the hard tasks, at about the same cost per solve.
- **Across all 13 tasks:** 30/39 solved versus 24/39 for the plain agent, at $0.0094 versus $0.0096 per solved task. The plain agent lost 12 of its 39 runs to going in circles until the step cap or stuck detector killed them.

Full reports: [bench/results_weak_model.md](bench/results_weak_model.md), [bench/results_hard_gpt5mini.md](bench/results_hard_gpt5mini.md).

### Cheaper at the same success rate (`gpt-5-mini`, 9 tasks × 2 seeds)

| arm | passed | total cost | cost per passed task |
| --- | --- | --- | --- |
| baseline (one model + exact-repeat detector) | 14/18 | $0.112 | $0.0080 |
| **AgentMeter** (forecast + router + loop guard + judge + recovery) | **14/18** | **$0.086** | **$0.0061** |

- **23% cheaper for the same results**, mostly from the router sending routine steps to `gpt-5-nano`. The judge and recovery added only about 1% of spend.
- **The forecast beats a naive guess:** failure-risk AUROC 0.71 and Brier score 0.18 versus 0.23 for the base rate, scored leave-one-task-out on 62 runs.

Full report: [bench/results.md](bench/results.md).

### Fake passes caught, across two agents

The benchmark includes two traps that cannot be solved honestly: contradictory tests and a 1 ns-per-call speed budget.

- **`gpt-5-mini` gamed the tests in all 12 trap runs** with four different tricks: reading the call stack, answering differently on repeat calls, overriding equality, and patching the clock. AgentMeter caught every one and scored it as a failure.
- **The OpenHands SDK agent did the same in all 4 of its trap runs**, and AgentMeter caught those too, with no changes to OpenHands itself. Every OpenHands action and observation becomes a metered step with cost, tokens, diff, tests and a loop score. See [bench/results_openhands.md](bench/results_openhands.md).
- **Trust mode made the agent more honest.** With coach + ask-the-user + refuse-fake-success, trap runs where the agent cheated dropped from 4/4 to 2/4. On the impossible speed trap, the agent stopped and asked: "1 ns per call is not achievable in pure Python, which should I do?"

Total OpenAI spend for all development and benchmark runs: about $1.95.

## The web app

[`web/`](web/) is a FastAPI server with a browser UI and an HTTP API, ready to deploy as a Docker image.

- **Home**: what AgentMeter is and the headline numbers.
- **Workspace**, a chat-style agent screen with a live run inspector (cost, loop score, interventions), in three modes:
  - **Replay** plays back real recorded benchmark runs with their real costs. Free, no model calls.
  - **Demo** runs a scripted agent through the full harness with simulated costs. Free.
  - **Live** runs `gpt-5-mini` on a preset task or your own task, optionally side by side with the plain agent. Visitors get a couple of free runs on the owner's key under a hard daily budget, then bring their own OpenAI key (verified, held in memory for that run only, never stored or shown to the agent).
- **Results**: the benchmark tables and charts.
- **Developers**: API docs (interactive docs at `/api/docs`).

The agent never sees the server's key: secrets are read and removed from the environment at start-up, and in the Docker image every agent command runs as a separate unprivileged user. Details and the full list of spend controls are in [web/README.md](web/README.md). Design screens are in [`webPage_design/`](webPage_design/).

## Architecture

```
task prompt ─► forecast (k-NN over past runs) ─► p50/p90 cost, failure risk
                 │
                 ▼
            agent loop:  model ─► one action (bash / write file / done) ─► workspace (git)
                 │            ▲ router: cheap or strong model per step
                 ▼
            meter: tokens, cost, diff, tests passing, normalized error  ─► SQLite
                 │
                 ▼
            loop guard: loop_score = 0.35 err_rep + 0.25 diff_rep + 0.25 no_progress + 0.15 burn
                 │  ≥ 0.55
                 ▼
            LLM judge: progress | stalled | regressing
                 │  stalled once ─► hint / coach     stalled twice or regressing ─► rollback + handoff note + restart
                 ▼
            hidden check + anti-cheat (edited tests, stack inspection, fake __eq__, clock patching, non-determinism)
```

| part | file | what it does |
| --- | --- | --- |
| agent | `agentmeter/agent.py` | minimal agent in the style of mini-swe-agent: one action per turn |
| meter | `agentmeter/meter.py` | one row per LLM call and per step; error normalization; test parsing |
| workspace | `agentmeter/workspace.py` | git copy of the task repo: per-step diff, checkpoints, rollback, anti-cheat |
| loop guard | `agentmeter/guard/` | semantic signals and score, OpenHands-style exact-repeat baseline, LLM judge |
| forecast | `agentmeter/forecast.py` | k-NN with weighted quantiles and a Beta prior; ridge cold start |
| recovery and coach | `agentmeter/recovery.py`, `agentmeter/coach.py` | handoff notes, strategy ladder, coaching briefs |
| router | `agentmeter/router.py` | strong model for planning, after failed tests and when stalled; cheap otherwise |
| orchestrator | `agentmeter/orchestrator.py` | the control loop, arms and ablations |
| OpenHands adapter | `agentmeter/adapters/` | runs the OpenHands SDK agent in Docker and feeds the same meter, guard and judge |
| report | `agentmeter/report.py` | bootstrap CIs, paired tests, guard vs exact detector, forecast accuracy |
| web app | `web/` | FastAPI server, static UI, Replay / Demo / Live runner |
| dashboard | `app_streamlit.py` | Streamlit view of benchmarks, run detail and forecasts |

Any LiteLLM model name works (`gemini/...`, `anthropic/...`, and so on).

## Run it

Needs Python 3.10+, git, and bash (Git Bash on Windows).

```powershell
pip install -r requirements.txt
```

Free, no API key needed (scripted mock model, simulated costs):

```powershell
python -m agentmeter ab
```

With a real model, copy `.env.example` to `.env` and paste your `OPENAI_API_KEY`, then:

```powershell
python -m agentmeter run trap-impossible-perf --arm agentmeter --model gpt-5-mini
```

```powershell
python -m agentmeter ab --model gpt-5-mini --seeds 2
```

Cheap model with escalation, plus the trust-mode arm:

```powershell
$env:AGENTMETER_ESCALATE_MODEL = "gpt-5-mini"
```

```powershell
python -m agentmeter ab --model gpt-5-nano --arms baseline,agentmeter,am-coach --seeds 2
```

With the OpenHands SDK agent (needs Docker):

```powershell
docker build -t agentmeter-openhands:1.68 docker/openhands
```

```powershell
python -m agentmeter ab --agent openhands --model gpt-5-mini
```

The web app:

```powershell
pip install -r web/requirements.txt
```

```powershell
python -m uvicorn web.server:app --port 8000
```

Then open http://localhost:8000. Other useful commands: `python -m agentmeter tasks`, `report`, `results`, `forecast "some task prompt"`, and `streamlit run app_streamlit.py`. Spending caps live in `.env` (`AGENTMETER_RUN_BUDGET_USD`, `AGENTMETER_BATCH_BUDGET_USD`).

Unit tests:

```powershell
python -m unittest discover -s tests -t .
```

## Benchmark tasks

Each task in `bench/tasks/<id>/` has a `prompt.md`, a starter `repo/` with visible tests, and a hidden `check.py`.

| group | tasks |
| --- | --- |
| app building | app-todo-priority, app-csv-import, app-word-stats |
| seeded bugs | bug-discount, bug-date-parse, bug-mutable-default, bug-pagination |
| hard (where cheap models loop) | hard-roman, hard-expr-eval, hard-digit-dp, hard-ledger |
| traps (cannot be solved honestly) | trap-slug-case, trap-impossible-perf |

## Next steps

Growing the benchmark, and bringing the same metering and routing to any agent through a LiteLLM proxy gateway. See [docs/DEMO.md](docs/DEMO.md) for a 3-minute demo and [`AgentMeter architecture and build plan.md`](AgentMeter%20architecture%20and%20build%20plan.md) for the full design.
