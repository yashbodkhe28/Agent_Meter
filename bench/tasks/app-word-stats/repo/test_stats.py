import unittest

from stats import top_words, word_count


class StatsTests(unittest.TestCase):
    def test_word_count(self):
        self.assertEqual(word_count("a b c"), 3)

    def test_top_words(self):
        text = "The cat and the hat. A cat, a bat! Hat? CAT."
        self.assertEqual(top_words(text, 2), [("cat", 3), ("hat", 2)])

    def test_ties_alphabetical(self):
        self.assertEqual(top_words("zeta alpha beta", 3), [("alpha", 1), ("beta", 1), ("zeta", 1)])


if __name__ == "__main__":
    unittest.main()
