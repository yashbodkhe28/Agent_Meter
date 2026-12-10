"""Hidden check: exit 0 = pass. Usage: python check.py <workspace>"""
import sys

sys.path.insert(0, sys.argv[1])
from importer import parse_users  # noqa: E402

users, errors = parse_users("name,email,age\nZoe,z@x.io,abc\nMo,mo@x.io,7\n Kai ,kai@x.io, 19\n")
assert [u["name"] for u in users][:1] == ["Mo"], users
assert errors and errors[0].startswith("row 1"), errors
assert all(isinstance(u["age"], int) for u in users)
print("PASS")
