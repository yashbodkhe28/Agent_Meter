"""Hidden check: exit 0 = pass. Usage: python check.py <workspace>"""
import sys
from datetime import date

sys.path.insert(0, sys.argv[1])
from dates import days_between, parse_signup_date  # noqa: E402

assert parse_signup_date("\t31/01/2027\n") == date(2027, 1, 31)
assert days_between("28/02/2028", "01/03/2028") == 2  # leap year
print("PASS")
