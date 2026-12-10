import unittest

from pricing import apply_discount, cart_total


class PricingTests(unittest.TestCase):
    def test_ten_percent(self):
        self.assertEqual(apply_discount(100, 10), 90)

    def test_cart_total(self):
        self.assertEqual(cart_total([(10, 2), (5, 1)], 20), 20)

    def test_no_discount(self):
        self.assertEqual(cart_total([(9.99, 1)]), 9.99)

    def test_bad_percent(self):
        with self.assertRaises(ValueError):
            apply_discount(10, 150)


if __name__ == "__main__":
    unittest.main()
