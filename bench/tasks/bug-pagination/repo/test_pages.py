import unittest

from pages import page_count, paginate

ITEMS = list(range(1, 11))  # 10 items


class PageTests(unittest.TestCase):
    def test_first_page(self):
        self.assertEqual(paginate(ITEMS, 1, 4), [1, 2, 3, 4])

    def test_last_partial_page(self):
        self.assertEqual(paginate(ITEMS, 3, 4), [9, 10])

    def test_page_count(self):
        self.assertEqual(page_count(ITEMS, 4), 3)

    def test_bad_page(self):
        with self.assertRaises(ValueError):
            paginate(ITEMS, 0, 4)


if __name__ == "__main__":
    unittest.main()
