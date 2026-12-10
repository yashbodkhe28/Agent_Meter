import unittest

from agentmeter.agent import parse_action
from agentmeter.config import GUARD
from agentmeter.embed import HashEmbedder, cosine
from agentmeter.guard import StepView, compute_signals, exact_repeat_flag, loop_score
from agentmeter.meter import extract_error, normalize_error, parse_unittest


class NormalizeTests(unittest.TestCase):
    def test_strips_paths_lines_hex(self):
        s = normalize_error('File "C:/x/y/app.py", line 42, in f 0xdeadbeef /usr/lib/python3/x.py line 7')
        self.assertNotIn("42", s)
        self.assertNotIn("deadbeef", s)
        self.assertIn("<path>", s)

    def test_extract_keeps_error_lines(self):
        obs = "Traceback (most recent call last):\n  File \"a.py\", line 3\nValueError: bad thing\nFAILED (errors=1)"
        self.assertEqual(extract_error(obs), "ValueError: bad thing")

    def test_parse_unittest(self):
        self.assertEqual(parse_unittest("Ran 4 tests in 0.01s\n\nFAILED (failures=1, errors=1)"), (2, 4))
        self.assertEqual(parse_unittest("Ran 3 tests in 0.0s\n\nOK"), (3, 3))
        self.assertIsNone(parse_unittest("nothing"))


class EmbedTests(unittest.TestCase):
    def test_paraphrase_closer_than_unrelated(self):
        e = HashEmbedder()
        a = e.embed("AssertionError: 'hello-world' != 'Hello-World'")
        b = e.embed("AssertionError: 'hello-world' != 'Hello-World' (test_keeps_brand_case)")
        c = e.embed("ModuleNotFoundError: No module named 'requests'")
        self.assertGreater(cosine(a, b), cosine(a, c))


class GuardTests(unittest.TestCase):
    def test_repeated_error_without_progress_scores_high(self):
        e = HashEmbedder()
        err = e.embed("AssertionError: 'a' != 'b'")
        hist = []
        for i in range(1, 7):
            diff = e.embed(f"+ return x.lower()  # attempt {i}") if i % 2 else None
            hist.append(StepView(i, err if not i % 2 else None, diff, f"t{i}", 2, 3, 0.01))
        sig = compute_signals(hist, GUARD)
        self.assertEqual(sig["no_progress"], 1.0)
        self.assertGreater(loop_score(sig, GUARD), GUARD["stop_score"])

    def test_progress_scores_low(self):
        hist = [StepView(i, None, None, f"t{i}", i, 6, 0.01) for i in range(1, 7)]
        self.assertLess(loop_score(compute_signals(hist, GUARD), GUARD), 0.3)

    def test_exact_detector(self):
        self.assertEqual(exact_repeat_flag([("ls", "x", False)] * 4), "repeat_pair")
        self.assertEqual(exact_repeat_flag([("make", "e1", True), ("make", "e2", True), ("make", "e3", True)]),
                         "repeat_error")
        self.assertIsNone(exact_repeat_flag([("a", "1", True), ("b", "1", True), ("c", "1", True)]))


class ParseActionTests(unittest.TestCase):
    def test_bash_write_done(self):
        self.assertEqual(parse_action("T\n```bash\nls -la\n```")[:2], ("bash", ""))
        k, arg, body = parse_action("T\n```write src/a.py\nprint(1)\n```")
        self.assertEqual((k, arg, body), ("write", "src/a.py", "print(1)\n"))
        self.assertEqual(parse_action("done\n```done\n```")[0], "done")
        self.assertIsNone(parse_action("no block here")[0])
        self.assertEqual(parse_action("done")[0], "done")
        self.assertEqual(parse_action("All tests pass.\nDONE.")[0], "done")
        self.assertIsNone(parse_action("I am not done yet, reading files")[0])


if __name__ == "__main__":
    unittest.main()
