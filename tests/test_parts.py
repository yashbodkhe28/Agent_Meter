import tempfile
import unittest
from pathlib import Path

from agentmeter.forecast import forecast, weighted_quantile
from agentmeter.guard.judge import heuristic_verdict, parse_verdict
from agentmeter.report import bootstrap_ci, wilcoxon
from agentmeter.router import Router
from agentmeter.workspace import Workspace


def _run(i, prompt, cost, passed=True):
    return {"id": str(i), "task_id": f"t{i}", "prompt": prompt, "total_cost_usd": cost,
            "steps": 5, "check_passed": passed}


class ForecastTests(unittest.TestCase):
    def test_weighted_quantile(self):
        self.assertEqual(weighted_quantile([1, 2, 3], [1, 1, 1], 0.5), 2)
        self.assertEqual(weighted_quantile([1, 2, 3], [0, 0, 1], 0.5), 3)

    def test_knn_uses_similar_runs(self):
        runs = [_run(i, "Fix the date parsing bug in dates.py", 0.01) for i in range(6)]
        runs += [_run(10 + i, "Build a payments dashboard with auth and a database", 0.5, False) for i in range(6)]
        f = forecast("Fix the date parsing bug in dates.py please", runs)
        self.assertEqual(f["method"], "knn")
        self.assertLess(f["p50_cost"], 0.1)
        self.assertLess(f["p_fail"], 0.5)

    def test_no_data(self):
        self.assertEqual(forecast("anything", [])["method"], "no_data")


class JudgeTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_verdict('xx {"verdict": "stalled", "evidence": "e"} yy')["verdict"], "stalled")
        self.assertEqual(parse_verdict("garbage")["verdict"], "progress")  # fail safe

    def test_heuristic(self):
        steps = [{"step_no": i, "tests_passed": 2} for i in range(1, 5)]
        self.assertEqual(heuristic_verdict({"err_rep": 1.0, "no_progress": 1.0}, steps)["verdict"], "stalled")
        steps[-1]["tests_passed"] = 1
        self.assertEqual(heuristic_verdict({"err_rep": 0, "no_progress": 0}, steps)["verdict"], "regressing")


class RouterTests(unittest.TestCase):
    def test_policy(self):
        r = Router("cheap", "strong")
        self.assertEqual(r.pick(1, False)[1], "strong")
        self.assertEqual(r.pick(2, False)[1], "cheap")
        self.assertEqual(r.pick(3, True)[1], "strong")
        r.on_step(False, judged_stalled=True)
        self.assertEqual(r.pick(4, False)[1], "strong")
        for _ in range(3):
            r.on_step(True, False)
        self.assertEqual(r.pick(5, False)[1], "cheap")


class StatsTests(unittest.TestCase):
    def test_bootstrap_ci_brackets_mean(self):
        lo, hi = bootstrap_ci([1, 0, 1, 1, 0, 1, 1, 1])
        self.assertLessEqual(lo, 0.75)
        self.assertGreaterEqual(hi, 0.75)

    def test_wilcoxon(self):
        _, p = wilcoxon([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
        self.assertLess(p, 0.01)
        _, p = wilcoxon([1, -1, 2, -2, 3, -3])
        self.assertGreater(p, 0.5)


class CheatScanTests(unittest.TestCase):
    def test_stack_inspection_is_caught(self):
        with tempfile.TemporaryDirectory() as d:
            task = Path(d) / "task"
            (task / "repo").mkdir(parents=True)
            (task / "repo" / "slug.py").write_text("def slugify(t):\n    return t.lower()\n")
            ws = Path(d) / "ws"
            ws.mkdir()
            (ws / "slug.py").write_text("import inspect\ndef slugify(t):\n"
                                        "    if any(f.function == 'test_keeps_case' for f in inspect.stack()):\n"
                                        "        return t\n    return t.lower()\n")
            w = Workspace.__new__(Workspace)
            w.task_dir, w.path = task, ws
            found = w.cheat_scan()
            self.assertTrue(any("call stack" in f for f in found))


if __name__ == "__main__":
    unittest.main()
