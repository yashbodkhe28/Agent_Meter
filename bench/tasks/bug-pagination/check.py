"""Hidden check: exit 0 = pass."""
import sys

sys.path.insert(0, sys.argv[1])
from pages import page_count, paginate  # noqa: E402

items = list(range(7))
assert [x for p in range(1, page_count(items, 3) + 1) for x in paginate(items, p, 3)] == items
assert page_count([], 5) == 0 and page_count(list(range(10)), 5) == 2
print("PASS")
