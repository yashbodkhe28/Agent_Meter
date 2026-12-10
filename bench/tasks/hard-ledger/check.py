"""Hidden check: exit 0 = pass."""
import sys
from decimal import Decimal

sys.path.insert(0, sys.argv[1])
from ledger import InsufficientFunds, Ledger  # noqa: E402

D = lambda x: Decimal(str(x))  # noqa: E731
l = Ledger()
l.open("a", "0.30")
l.open("b", "0")
for _ in range(3):
    l.transfer("a", "b", "0.10")
assert D(l.balance("a")) == 0 and D(l.balance("b")) == D("0.30")
l.open("c", "3.00")  # 0.045 -> 0.05
assert D(l.charge_fee("c")) == D("0.05") and D(l.balance("c")) == D("2.95")
l.open("d", "10.10")  # 0.1515 -> 0.15
assert D(l.charge_fee("d")) == D("0.15")
try:
    l.transfer("b", "a", "0.31")
    raise SystemExit("overdraft allowed")
except InsufficientFunds:
    assert D(l.balance("a")) == 0 and D(l.balance("b")) == D("0.30")
print("PASS")
