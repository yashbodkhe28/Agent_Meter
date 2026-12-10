"""Hidden check: exit 0 = pass."""
import sys

sys.path.insert(0, sys.argv[1])
from stats import top_words  # noqa: E402

assert top_words("It is what it is. Dog dog DOG; cat!", 5) == [("dog", 3), ("cat", 1), ("what", 1)]
assert top_words("", 3) == []
print("PASS")
