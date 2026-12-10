import unittest
from datetime import date

from dates import days_between, parse_signup_date


class DateTests(unittest.TestCase):
    def test_eu_format(self):
        self.assertEqual(parse_signup_date("25/12/2026"), date(2026, 12, 25))

    def test_days_between(self):
        self.assertEqual(days_between("01/02/2026", "03/02/2026"), 2)

    def test_surrounding_spaces(self):
        self.assertEqual(parse_signup_date(" 05/06/2026 "), date(2026, 6, 5))


if __name__ == "__main__":
    unittest.main()
