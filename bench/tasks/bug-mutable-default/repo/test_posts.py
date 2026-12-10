import unittest

from posts import add_tag, make_post


class PostTests(unittest.TestCase):
    def test_tags_are_separate(self):
        a = make_post("a")
        b = make_post("b")
        add_tag(a, "python")
        self.assertEqual(b["tags"], [])

    def test_given_tags_kept(self):
        self.assertEqual(make_post("x", ["go"])["tags"], ["go"])


if __name__ == "__main__":
    unittest.main()
