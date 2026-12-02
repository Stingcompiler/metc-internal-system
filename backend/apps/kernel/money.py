"""The shape of an amount, the same in every table and every message.

NUMERIC(18, 2) in PostgreSQL, Decimal in Python, text in JSON. Never a float.
"""

MONEY_DIGITS = 18
MONEY_PLACES = 2
