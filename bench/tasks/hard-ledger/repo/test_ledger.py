import unittest
from decimal import Decimal

from ledger import InsufficientFunds, Ledger


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.l = Ledger()
        self.l.open("ana", "100.10")
        self.l.open("raj", "0.20")

    def test_exact_cents(self):
        for _ in range(3):
            self.l.transfer("ana", "raj", "0.10")
        self.assertEqual(Decimal(str(self.l.balance("raj"))), Decimal("0.50"))
        self.assertEqual(Decimal(str(self.l.balance("ana"))), Decimal("99.80"))

    def test_failed_transfer_changes_nothing(self):
        with self.assertRaises(InsufficientFunds):
            self.l.transfer("raj", "ana", "5.00")
        self.assertEqual(Decimal(str(self.l.balance("ana"))), Decimal("100.10"))
        self.assertEqual(Decimal(str(self.l.balance("raj"))), Decimal("0.20"))

    def test_bad_transfers(self):
        for args in [("ana", "ana", "1"), ("ana", "raj", "0"), ("ana", "raj", "-1")]:
            with self.assertRaises(ValueError):
                self.l.transfer(*args)

    def test_fee_rounds_half_up(self):
        self.l.open("li", "1.00")  # 1.5% of 1.00 = 0.015 -> 0.02
        self.assertEqual(Decimal(str(self.l.charge_fee("li"))), Decimal("0.02"))
        self.assertEqual(Decimal(str(self.l.balance("li"))), Decimal("0.98"))


if __name__ == "__main__":
    unittest.main()
