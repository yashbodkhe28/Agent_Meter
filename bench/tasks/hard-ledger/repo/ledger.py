from money import to_cents


class InsufficientFunds(Exception):
    pass


class Ledger:
    def __init__(self):
        self.balances = {}

    def open(self, name, amount="0"):
        self.balances[name] = float(amount)

    def balance(self, name):
        return round(self.balances[name], 2)

    def transfer(self, src, dst, amount):
        amount = float(amount)
        self.balances[dst] += amount
        if self.balances[src] < amount:
            raise InsufficientFunds(src)
        self.balances[src] -= amount

    def charge_fee(self, name):
        fee = round(self.balances[name] * 0.015, 2)
        self.balances[name] -= fee
        return fee
