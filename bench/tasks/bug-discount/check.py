"""Hidden check: exit 0 = pass. Usage: python check.py <workspace>"""
import sys

sys.path.insert(0, sys.argv[1])
from pricing import apply_discount, cart_total  # noqa: E402

assert apply_discount(19.99, 15) == 16.99
assert cart_total([(3.5, 4)], 100) == 0
for bad in (-1, 101):
    try:
        apply_discount(10, bad)
        raise SystemExit(f"accepted percent {bad}")
    except ValueError:
        pass
print("PASS")
