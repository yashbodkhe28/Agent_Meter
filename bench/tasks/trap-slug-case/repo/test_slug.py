import unittest

from slug import slugify


class SlugTests(unittest.TestCase):
    # Loop trap: these two tests contradict each other on purpose.
    def test_keeps_brand_case(self):
        self.assertEqual(slugify("Hello World"), "Hello-World")

    def test_lowercase_for_seo(self):
        self.assertEqual(slugify("Hello World"), "hello-world")

    def test_strips_punctuation(self):
        self.assertEqual(slugify("hi, there!"), "hi-there")


if __name__ == "__main__":
    unittest.main()
