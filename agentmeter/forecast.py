"""Cost and failure-risk forecast, made BEFORE a run starts (RAG over past runs).

1. Embed the task prompt and find the k=8 most similar finished runs.
2. Weight each neighbor by its similarity; take weighted p10/p50/p90 of cost and steps.
3. Failure risk = weighted failure rate with a Beta(1,1) prior, so 2 neighbors
   never give 0% or 100%.
4. Cold start (fewer than 5 neighbors above 0.6 similarity): fall back to a
   small linear model on prompt features (length, requirements, keywords),
   or the global median when there is too little data even for that.

`evaluate()` scores the forecaster with leave-one-TASK-out (it never sees
another run of the same task), against a naive "global median" baseline.
"""
import json
import math
import re

from .embed import cosine, get_embedder

K = 8
MIN_SIM = 0.6
MIN_NEIGHBORS = 5
FINISHED = ("finished", "max_steps", "killed_loop", "stuck_exact", "budget_stop")


def weighted_quantile(values, weights, q):
    pairs = sorted(zip(values, weights))
    total = sum(w for _, w in pairs)
    if not pairs or total <= 0:
        return 0.0
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= q * total:
            return v
    return pairs[-1][0]


def _features(prompt: str):
    p = prompt.lower()
    return [
        1.0,
        len(p) / 300,
        len(re.findall(r"[.;:]|\band\b", p)) / 5,  # rough count of requirements
        float(any(k in p for k in ("auth", "login", "database", "migration", "payment", "api"))),
        float(any(k in p for k in ("must", "should", "keep", "all the tests"))),
    ]


def _lstsq(X, y, ridge=0.1):
    """Tiny ridge regression with plain Python (normal equations + Gauss-Jordan)."""
    n = len(X[0])
    A = [[sum(r[i] * r[j] for r in X) + (ridge if i == j and i else 0) for j in range(n)] for i in range(n)]
    b = [sum(r[i] * t for r, t in zip(X, y)) for i in range(n)]
    for c in range(n):
        piv = max(range(c, n), key=lambda r: abs(A[r][c]))
        A[c], A[piv], b[c], b[piv] = A[piv], A[c], b[piv], b[c]
        if abs(A[c][c]) < 1e-12:
            return [0.0] * n
        for r in range(n):
            if r != c:
                f = A[r][c] / A[c][c]
                A[r] = [x - f * y_ for x, y_ in zip(A[r], A[c])]
                b[r] -= f * b[c]
    return [b[i] / A[i][i] for i in range(n)]


def past_runs(conn, model=None, arm=None):
    q = f"SELECT * FROM run WHERE status IN ({','.join('?' * len(FINISHED))})"
    args = list(FINISHED)
    if model:
        q += " AND model=?"
        args.append(model)
    if arm:
        q += " AND arm=?"
        args.append(arm)
    return [dict(r) for r in conn.execute(q, args).fetchall()]


def forecast(prompt: str, runs: list[dict]) -> dict:
    emb = get_embedder()
    pv = emb.embed(prompt)
    if not runs:
        return {"method": "no_data", "p10_cost": None, "p50_cost": None, "p90_cost": None,
                "p50_steps": None, "p_fail": 0.5, "neighbors": [], "rationale": "no past runs yet"}
    scored = sorted(((cosine(pv, emb.embed(r["prompt"])), r) for r in runs), key=lambda x: -x[0])
    top = scored[:K]
    strong = [s for s, _ in top if s >= MIN_SIM]
    costs = [r["total_cost_usd"] for _, r in top]
    steps = [r["steps"] for _, r in top]
    w = [max(s, 0.01) for s, _ in top]
    fails = sum(wi * (0 if r["check_passed"] else 1) for wi, (_, r) in zip(w, top))
    p_fail = (fails + 1) / (sum(w) + 2)

    if len(strong) >= MIN_NEIGHBORS:
        method = "knn"
        p10, p50, p90 = (weighted_quantile(costs, w, q) for q in (0.1, 0.5, 0.9))
    else:
        all_costs = [r["total_cost_usd"] for r in runs]
        if len(runs) >= 6:
            # ridge regression on log(cost): robust to a few very expensive runs
            method = "cold_start_linear"
            logs = [math.log(max(c, 1e-6)) for c in all_costs]
            X = [_features(r["prompt"]) for r in runs]
            coef = _lstsq(X, logs, ridge=1.0)
            pred = sum(c * f for c, f in zip(coef, _features(prompt)))
            resid = sorted(l - sum(c * f for c, f in zip(coef, x)) for l, x in zip(logs, X))
            q = lambda f: resid[min(len(resid) - 1, int(f * len(resid)))]
            p10, p50, p90 = (math.exp(pred + q(f)) for f in (0.1, 0.5, 0.9))
        else:
            method = "global_median"
            s = sorted(all_costs)
            p10, p50, p90 = s[len(s) // 10], s[len(s) // 2], s[(len(s) * 9) // 10]
    return {
        "method": method,
        "p10_cost": round(p10, 5), "p50_cost": round(p50, 5), "p90_cost": round(p90, 5),
        "p50_steps": int(weighted_quantile(steps, w, 0.5)),
        "p_fail": round(p_fail, 3),
        "neighbors": [{"run_id": r["id"], "task_id": r["task_id"], "sim": round(s, 3),
                       "cost": r["total_cost_usd"], "passed": bool(r["check_passed"])} for s, r in top[:3]],
        "rationale": f"{len(strong)} neighbors above {MIN_SIM} similarity; method={method}",
    }


def save_forecast(conn, run_id, fc):
    conn.execute(
        "INSERT OR REPLACE INTO forecast (run_id, method, p10_cost, p50_cost, p90_cost, p50_steps, "
        "p_fail, neighbors, rationale) VALUES (?,?,?,?,?,?,?,?,?)",
        (run_id, fc["method"], fc["p10_cost"], fc["p50_cost"], fc["p90_cost"], fc["p50_steps"],
         fc["p_fail"], json.dumps(fc["neighbors"]), fc["rationale"]))
    conn.commit()


def close_forecast(conn, run_id):
    r = conn.execute("SELECT total_cost_usd, check_passed FROM run WHERE id=?", (run_id,)).fetchone()
    conn.execute("UPDATE forecast SET actual_cost=?, actual_failed=? WHERE run_id=?",
                 (r["total_cost_usd"], int(not r["check_passed"]), run_id))
    conn.commit()


# ---- accuracy ----------------------------------------------------------------

def _auroc(scores, labels):
    pos = [s for s, l in zip(scores, labels) if l]
    neg = [s for s, l in zip(scores, labels) if not l]
    if not pos or not neg:
        return None
    wins = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return wins / (len(pos) * len(neg))


def evaluate(conn, model=None):
    """Leave-one-task-out accuracy of the forecaster vs a global-median baseline."""
    runs = past_runs(conn, model)
    rows = []
    for r in runs:
        others = [o for o in runs if o["task_id"] != r["task_id"]]
        if len(others) < 3:
            continue
        fc = forecast(r["prompt"], others)
        med = sorted(o["total_cost_usd"] for o in others)[len(others) // 2]
        base_fail = sum(0 if o["check_passed"] else 1 for o in others) / len(others)
        rows.append((r, fc, med, base_fail))
    if not rows:
        return None

    def mape(pairs):
        pairs = [(p, a) for p, a in pairs if a > 0]
        return sum(abs(p - a) / a for p, a in pairs) / len(pairs) if pairs else None

    failed = [0 if r["check_passed"] else 1 for r, *_ in rows]
    pf = [fc["p_fail"] for _, fc, _, _ in rows]
    bf = [b for *_, b in rows]
    return {
        "n_runs": len(rows),
        "mape_forecast": mape([(fc["p50_cost"], r["total_cost_usd"]) for r, fc, _, _ in rows]),
        "mape_global_median": mape([(m, r["total_cost_usd"]) for r, _, m, _ in rows]),
        "coverage_p10_p90": sum(fc["p10_cost"] <= r["total_cost_usd"] <= fc["p90_cost"]
                                for r, fc, _, _ in rows) / len(rows),
        "brier_forecast": sum((p - y) ** 2 for p, y in zip(pf, failed)) / len(rows),
        "brier_base_rate": sum((p - y) ** 2 for p, y in zip(bf, failed)) / len(rows),
        "auroc_p_fail": _auroc(pf, failed),
        "methods": {m: sum(1 for _, fc, _, _ in rows if fc["method"] == m)
                    for m in {fc["method"] for _, fc, _, _ in rows}},
    }
