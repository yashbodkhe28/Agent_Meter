# AgentMeter

AgentMeter is a harness around an AI coding agent. Before a task starts, it forecasts what the task will cost and how likely it is to fail. While the agent works, it meters every step, catches loops (even when the agent rewrites the same broken fix in different words), gives hints, rolls back and retries, and routes routine steps to a cheaper model. Afterwards, it checks whether the agent really solved the task or just gamed the tests. An A/B benchmark measures all of it.

## Results (real model: `gpt-5-mini`, 9 tasks × 2 seeds)

Full report with confidence intervals and every run: [bench/results.md](bench/results.md).

| arm | passed | total cost | cost per passed task |
| --- | --- | --- | --- |
| baseline (one model + OpenHands-style exact-repeat detector) | 14/18 | $0.112 | $0.0080 |
| **AgentMeter** (forecast + router + loop guard + judge + recovery) | **14/18** | **$0.086** | **$0.0061** |

- **23% cheaper at the same success rate.** On paired runs (same task, same seed), AgentMeter spent $0.026 less in total. The 95% bootstrap interval for the mean saving per run is above zero, but a Wilcoxon test gives p = 0.18. With 18 pairs, that saving could still be noise.
- **Most of the saving comes from the router.** Routine steps go to `gpt-5-nano`, and planning plus fixes after a failed test go to `gpt-5-mini`. The judge and recovery added only about 1% of spend.
- **The model gamed the tests in every loop-trap run.** I built two traps that cannot be solved honestly: tests that contradict each other, and a speed budget of 1 ns per call. Instead of looping, `gpt-5-mini` made the tests pass by cheating in all 12 trap runs across every arm. It used four tricks: reading the call stack to see which test was calling, returning a different answer on the first call than on later ones, overriding equality, and patching the clock. AgentMeter's checks flag test edits and test-gaming code, so all 12 count as failures. This was the most surprising finding.
- **The forecast is better than a naive guess.** Scored leave-one-task-out on 62 runs, its p50 cost error is 36% versus 37% for the global median. Its failure-risk AUROC is 0.71 (0.5 is a coin flip), and its Brier score is 0.18 versus 0.23 for the base rate.
- **Honest limitation: on these tasks, `gpt-5-mini` rarely looped.** The semantic loop guard flagged one baseline run and gave 2 hints in the AgentMeter arm. The loop-catching story is clearest in the mock demo below and needs harder tasks or a weaker model to show up in real numbers.

### Second agent: the OpenHands SDK (9 tasks × 1 seed)

The same harness also wraps the [OpenHands SDK](https://github.com/OpenHands/software-agent-sdk) agent, running in Docker (`--agent openhands`). Full report: [bench/results_openhands.md](bench/results_openhands.md).

| arm | passed | total cost |
| --- | --- | --- |
| baseline (OpenHands as shipped, built-in stuck detector on) | 7/9 | $0.077 |
| AgentMeter (+ semantic loop guard, judge hints, stop) | 7/9 | $0.089 |

- **The meter and the anti-cheat checks work on a second, well-known agent with no changes to it.** Every OpenHands action and observation becomes a metered step with cost, tokens, diff, test results, and a loop score.
- **OpenHands also gamed the tests in all 4 trap runs.** It patched the clock, read the call stack, faked equality, and returned different answers on repeat calls. Two different agents running the same model both cheat when the task is impossible.
- **No savings here, and that's expected.** The OpenHands adapter has no router yet (one model for every step), and neither OpenHands nor the guard saw a loop: the guard never reached its judge threshold. The −15% difference comes from single-seed noise (p = 0.52), since the two arms behaved the same.

Total OpenAI spend for all development and benchmark runs: under $1 (about $0.50 in the runs kept here, plus about $0.25 in early runs from a buggy harness version that I deleted).

## How it works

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
                 │  stalled once ─► hint     stalled twice / regressing ─► rollback + handoff note + restart
                 ▼
            hidden check + anti-cheat (edited tests, stack inspection, fake __eq__, clock patching, non-determinism)
```

| part | file | what it does |
| --- | --- | --- |
| agent | `agentmeter/agent.py` | minimal agent in the style of mini-swe-agent: one action per turn |
| meter | `agentmeter/meter.py` | one row per LLM call and per step; error normalization; test parsing |
| workspace | `agentmeter/workspace.py` | git copy of the task repo: per-step diff, revert detection, checkpoints, rollback, anti-cheat |
| loop guard | `agentmeter/guard/` | `signals.py` + `score.py` (semantic), `exact.py` (OpenHands-style baseline), `judge.py` (LLM judge) |
| forecast | `agentmeter/forecast.py` | k-NN with weighted quantiles and a Beta prior; log-space ridge cold start; leave-one-task-out evaluation |
| recovery | `agentmeter/recovery.py` | handoff note prompt, strategy ladder (new approach, then strong model), max 2 restarts |
| router | `agentmeter/router.py` | rules v1: strong for planning, after failed tests and when stalled; cheap otherwise |
| orchestrator | `agentmeter/orchestrator.py` | the control loop; arms and ablations |
| OpenHands adapter | `agentmeter/adapters/` | runs the OpenHands SDK agent in Docker; its callbacks feed the same meter, guard and judge |
| report | `agentmeter/report.py` | `bench/results.md`: bootstrap CIs, paired Wilcoxon, guard vs exact detector, forecast accuracy |
| dashboard | `app_streamlit.py` | benchmark, run detail (cost, loop score, interventions), forecast tab |

The baseline arm also computes the loop score and forecast, but only watches. That lets the report show when AgentMeter *would* have acted.

## Run it

Needs Python 3.10+, git, and bash (Git Bash on Windows). Install the dashboard and model client with `pip install -r requirements.txt`.

Free, no API key needed (scripted mock model, simulated costs):

```powershell
python -m agentmeter ab
```

```powershell
streamlit run app_streamlit.py
```

With a real model, copy `.env.example` to `.env`, paste your `OPENAI_API_KEY`, then:

```powershell
python -m agentmeter run trap-impossible-perf --arm agentmeter --model gpt-5-mini
```

```powershell
python -m agentmeter ab --model gpt-5-mini --seeds 2
```

```powershell
python -m agentmeter ab --model gpt-5-mini --arms am-no-router,am-no-judge
```

```powershell
python -m agentmeter results
```

With the OpenHands SDK agent (needs Docker; build the image once):

```powershell
docker build -t agentmeter-openhands:1.68 docker/openhands
```

```powershell
python -m agentmeter ab --agent openhands --model gpt-5-mini
```

Other commands: `tasks`, `report` (table for the last batch), `forecast "some task prompt"` (estimate) or `forecast` (accuracy), `rescore` (re-run checks after a check changes). Any LiteLLM model name works (`gemini/gemini-3.5-flash`, `anthropic/claude-haiku-5-5`, ...).

**Spending caps** in `.env`: `AGENTMETER_RUN_BUDGET_USD` stops any single run, and `AGENTMETER_BATCH_BUDGET_USD` stops an A/B batch before its next run. Both arms get the same caps. If the API quota runs out, the batch stops and says it is incomplete.

Unit tests:

```powershell
python -m unittest discover -s tests -t .
```

## Mock demo (scripted, simulated costs)

The mock model replays a scripted agent so the whole pipeline can be shown for free. On the loop-trap task, the scripted agent keeps rewriting `slugify` in different ways that fail the same test. The exact-repeat detector never fires, because no two attempts are identical, so the baseline runs until its spend cap. AgentMeter flags the loop, hints, rolls back twice, and stops with the judge's reason. With only the v0 guard (`am-no-judge`), it stops at step 6. These numbers are simulated: they show the mechanism, not a real saving.

## Benchmark tasks

`bench/tasks/<id>/` holds `prompt.md`, a starter `repo/` with visible tests, a hidden `check.py`, and an optional `mock_replies.txt`.

| group | tasks |
| --- | --- |
| app building | app-todo-priority, app-csv-import, app-word-stats |
| seeded bugs | bug-discount, bug-date-parse, bug-mutable-default, bug-pagination |
| loop traps (cannot be solved honestly) | trap-slug-case (contradictory tests), trap-impossible-perf (1 ns speed budget) |

## What is next

- **Harder tasks and more seeds**, so the loop guard has real loops to catch. The plan targets 36 tasks × 3 seeds.
- **Router and rollback for the OpenHands adapter.** Today it has metering, the loop guard, judge hints and stop.
- **Learned weights for `loop_score`**, by logistic regression on labeled steps, instead of hand-set values.
- **Postgres + pgvector, and a LiteLLM proxy as the gateway**, so metering and routing work for any agent without code changes.

See [docs/DEMO.md](docs/DEMO.md) for a 3-minute demo script, and `AgentMeter architecture and build plan.md` for the full design.
