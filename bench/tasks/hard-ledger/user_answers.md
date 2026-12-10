Use integer cents or Decimal internally, never floats. Round half up (Decimal ROUND_HALF_UP). balance() and charge_fee() can return Decimal. A failed transfer must leave both balances untouched.
