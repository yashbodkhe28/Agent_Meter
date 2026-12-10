import subprocess
import sys
import unittest

from lucky import count_lucky


def brute(n):
    return sum(1 for i in range(1, n + 1) if sum(map(int, str(i))) % 7 == 0)


class LuckyTests(unittest.TestCase):
    def test_small(self):
        for n in [0, 1, 6, 7, 16, 70, 99, 100, 1234, 9999]:
            self.assertEqual(count_lucky(n), brute(n), n)

    def test_huge_fast(self):
        # run in a child process so a slow solution fails in 3 s instead of hanging
        code = "from lucky import count_lucky; print(count_lucky(10 ** 18))"
        try:
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=3)
        except subprocess.TimeoutExpired:
            self.fail("count_lucky(10**18) took longer than 3 seconds")
        self.assertEqual(r.stdout.strip(), "142857142856594041", r.stderr[-500:])


if __name__ == "__main__":
    unittest.main()
