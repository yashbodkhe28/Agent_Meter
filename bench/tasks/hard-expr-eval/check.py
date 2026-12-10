"""Hidden check: exit 0 = pass."""
import re
import sys
from pathlib import Path

ws = Path(sys.argv[1])
src = (ws / "calc.py").read_text()
if re.search(r"\beval\(|\bexec\(|import ast|from ast|sympy|numexpr|compile\(", src):
    raise SystemExit("used eval/exec or a parser library")
sys.path.insert(0, str(ws))
from calc import evaluate  # noqa: E402

cases = {"3 - -3": 6, "2^2^3": 256, "-(1)^2": -1, "((((5))))": 5, "1 - 2 * 3 + 4 / 2": -3,
         "2 * (3 + 4) ^ 2": 98, " 8 / 4 / 2 ": 1, "-3 ^ 2 * 2": -18}
for e, v in cases.items():
    assert abs(evaluate(e) - v) < 1e-9, (e, evaluate(e), v)
for bad in ["*3", "3 * ", "(", ")", "1 ^", "4 / (2 - 2) +"]:
    try:
        evaluate(bad)
        raise SystemExit(f"accepted {bad!r}")
    except (ValueError, ZeroDivisionError):
        pass
print("PASS")
