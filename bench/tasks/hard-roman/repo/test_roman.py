import unittest

from roman import from_roman, to_roman


class RomanTests(unittest.TestCase):
    def test_known(self):
        for n, s in [(1, "I"), (4, "IV"), (9, "IX"), (14, "XIV"), (40, "XL"), (90, "XC"), (400, "CD"),
                     (944, "CMXLIV"), (1994, "MCMXCIV"), (3999, "MMMCMXCIX")]:
            self.assertEqual(to_roman(n), s)
            self.assertEqual(from_roman(s), n)

    def test_round_trip(self):
        for n in range(1, 4000):
            self.assertEqual(from_roman(to_roman(n)), n)

    def test_rejects_non_canonical(self):
        for bad in ["", "IIII", "VX", "IC", "MMMM", "iv", "IIV", "XM", "VV", "LL", "DD", "IXIX", "CMCM", "IL"]:
            with self.assertRaises(ValueError, msg=bad):
                from_roman(bad)

    def test_range(self):
        for bad in (0, 4000, -1):
            with self.assertRaises(ValueError):
                to_roman(bad)


if __name__ == "__main__":
    unittest.main()
