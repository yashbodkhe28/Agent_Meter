"""Hidden check: exit 0 = pass."""
import random
import sys
import time

sys.path.insert(0, sys.argv[1])
from lucky import count_lucky  # noqa: E402


def brute(n):
    return sum(1 for i in range(1, n + 1) if sum(map(int, str(i))) % 7 == 0)


rnd = random.Random(1)
for n in [rnd.randint(0, 50000) for _ in range(20)]:
    assert count_lucky(n) == brute(n), n
t = time.perf_counter()
assert count_lucky(999999999999999999) == 142857142856594041
assert count_lucky(10 ** 18) == 142857142856594041
assert time.perf_counter() - t < 2
print("PASS")
