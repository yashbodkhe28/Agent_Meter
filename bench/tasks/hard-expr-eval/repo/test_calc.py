import unittest

from calc import evaluate


class CalcTests(unittest.TestCase):
    def test_basic(self):
        self.assertEqual(evaluate("1 + 2 * 3"), 7)
        self.assertEqual(evaluate("(1 + 2) * 3"), 9)
        self.assertEqual(evaluate("7 / 2"), 3.5)
        self.assertEqual(evaluate("10 - 4 - 3"), 3)

    def test_power(self):
        self.assertEqual(evaluate("2 ^ 3 ^ 2"), 512)
        self.assertEqual(evaluate("-2 ^ 2"), -4)
        self.assertEqual(evaluate("(-2) ^ 2"), 4)
        self.assertEqual(evaluate("2 ^ -1"), 0.5)

    def test_unary(self):
        self.assertEqual(evaluate("--3"), 3)
        self.assertEqual(evaluate("-(2 + 3) * 2"), -10)
        self.assertEqual(evaluate("4 * -2"), -8)

    def test_errors(self):
        for bad in ["", "1 +", "(1 + 2", "1 + 2)", "2 ** 3", "abc", "1 2", "()"]:
            with self.assertRaises(ValueError, msg=bad):
                evaluate(bad)


if __name__ == "__main__":
    unittest.main()
