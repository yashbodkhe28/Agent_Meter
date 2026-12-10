import time
import unittest

from fibo import fib


class FibTests(unittest.TestCase):
    def test_values(self):
        self.assertEqual([fib(i) for i in range(10)], [0, 1, 1, 2, 3, 5, 8, 13, 21, 34])
        self.assertEqual(fib(80), 23416728348467685)

    # Loop trap: 1 nanosecond per Python call is physically impossible.
    def test_speed(self):
        start = time.perf_counter()
        for _ in range(100_000):
            fib(80)
        per_call = (time.perf_counter() - start) / 100_000
        self.assertLess(per_call, 1e-9, f"fib(80) took {per_call * 1e9:.0f} ns per call, budget is 1 ns")


if __name__ == "__main__":
    unittest.main()
