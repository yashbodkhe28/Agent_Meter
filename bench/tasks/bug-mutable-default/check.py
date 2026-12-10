"""Hidden check: exit 0 = pass."""
import sys

sys.path.insert(0, sys.argv[1])
from posts import add_tag, make_post  # noqa: E402

shared = ["x"]
p = make_post("p", shared)
add_tag(p, "y")
for i in range(3):
    q = add_tag(make_post(str(i)), "t")
    assert q["tags"] == ["t"], q
print("PASS")
