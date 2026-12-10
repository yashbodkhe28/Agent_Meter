"""Hidden check: exit 0 = pass. Usage: python check.py <workspace>"""
import sys

sys.path.insert(0, sys.argv[1])
from todo import TodoList  # noqa: E402

t = TodoList()
t.add("a", priority="low")
t.add("b", priority="high")
t.add("c")
t.add("d", priority="high")
t.complete("d")
t.add("e", priority="high")
assert [i["title"] for i in t.by_priority()] == ["b", "e", "c", "a"], "order or stability wrong"
try:
    t.add("x", priority="HIGHEST")
    raise SystemExit("bad priority accepted")
except ValueError:
    pass
print("PASS")
