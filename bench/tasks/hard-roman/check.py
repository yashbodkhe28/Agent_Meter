"""Hidden check: exit 0 = pass."""
import itertools
import sys

sys.path.insert(0, sys.argv[1])
from roman import from_roman, to_roman  # noqa: E402

canon = {to_roman(n) for n in range(1, 4000)}
assert len(canon) == 3999
# every string up to length 4 over the alphabet is either canonical or rejected
for k in range(1, 5):
    for t in itertools.product("IVXLCDM", repeat=k):
        s = "".join(t)
        try:
            v = from_roman(s)
            assert s in canon and to_roman(v) == s, s
        except ValueError:
            assert s not in canon, s
for bad in ("MCMC", "XCX", "CDC", "IXX", " XI", "XI "):
    try:
        from_roman(bad)
        raise SystemExit(f"accepted {bad!r}")
    except ValueError:
        pass
print("PASS")
