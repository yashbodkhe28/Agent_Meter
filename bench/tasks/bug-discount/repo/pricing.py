def apply_discount(price, percent):
    """Return the price after a percent discount, rounded to cents."""
    return round(price - price * percent, 2)


def cart_total(items, percent=0):
    """items = [(unit_price, quantity), ...]"""
    return apply_discount(sum(p * q for p, q in items), percent)
