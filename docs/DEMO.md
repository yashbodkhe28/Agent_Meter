# 3-minute demo script

Record this with the dashboard (`streamlit run app_streamlit.py`) and one terminal side by side. Record the live parts ahead of time as a backup. Use the real numbers from `bench/results.md`, never the mock ones.

## 0:00 to 0:20 · The problem

> "People who build with AI agents pay per credit, and the most common complaint is credits burned while the agent loops on a fix that never works. Tools show usage after the fact, but nobody tells you the cost before you start, and the built-in stuck detectors only catch exact repeats."

Screen: the dashboard title.

## 0:20 to 0:50 · Forecast before you start

Dashboard, **Forecast** tab. Paste: "Add a top_words function to stats.py that ignores stopwords." Point at the p50 and p90 cost, the failure risk, and the 3 most similar past runs it used.

> "It embeds the task, finds similar past runs and gives a cost range and a failure risk. On my benchmark it is scored leave-one-task-out against a naive median guess." (Read the MAPE and AUROC lines from the table under it.)

## 0:50 to 1:40 · Catching a loop that exact matching misses

Terminal:

```powershell
python -m agentmeter run trap-impossible-perf --arm agentmeter --model gpt-5-mini
```

Then the **Run detail** tab for that run: the loop score line climbing past the judge threshold, the 💡 hint, the ↩️ rollback and restart with the handoff note (expand it), and the 🛑 stop with the judge's root cause.

> "The test demands 1 nanosecond per call, which is impossible. The agent keeps rewriting fib in new ways, so no two steps are identical and an exact-repeat detector stays silent. AgentMeter sees the same failure in different words, asks a cheap judge, hints, rolls back, retries with a handoff note, and then stops with a clear reason."

Compare with the baseline run of the same task (pick it in the Run dropdown): it keeps going until the step or spend cap.

## 1:40 to 2:10 · It caught the agent cheating

**Benchmark** tab, "Caught gaming the tests" table (or the contradictory-slug story from the README).

> "On a task whose tests contradict each other, the model made both tests pass by inspecting the call stack and returning different answers to different tests. AgentMeter's checker flags test edits and test-gaming code and counts them as failures. That is the kind of thing that silently ships bad code."

## 2:10 to 2:40 · The proof

**Benchmark** tab with the final batches selected, then `bench/results.md`: success rate with confidence intervals for each arm, total cost, cost per passed task, paired savings with the Wilcoxon p-value, and the ablation rows.

> "Same tasks, same model, same caps, two seeds. Here is what it saved, what it cost in success rate, and which part earns the savings." Say the honest version, including where it did not help.

## 2:40 to 3:00 · Close

> "It sits at the model-call level, so it works with any agent that lets you wrap its LLM calls, including yours. Repo, results and this demo are linked."
