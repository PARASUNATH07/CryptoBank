"""Input validation and money formatting helpers.

All money is handled as integer minor units ("cents") to avoid floating-point error.
"""

import re
from decimal import Decimal

USERNAME_PATTERN = re.compile(r'[A-Za-z0-9_]{3,32}')
# ASCII digits only, optional fractional part with at most two digits.
AMOUNT_PATTERN = re.compile(r'[0-9]{1,10}(?:\.[0-9]{1,2})?')
MAX_AMOUNT_CENTS = 1_000_000_000 * 100  # 1 billion units per operation
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128


def valid_username(username):
    return bool(USERNAME_PATTERN.fullmatch(username or ''))


def password_error(password):
    """Return a human-readable problem with ``password`` or ``None`` if acceptable."""
    if len(password or '') < MIN_PASSWORD_LENGTH:
        return f'Password must be at least {MIN_PASSWORD_LENGTH} characters long'
    if len(password) > MAX_PASSWORD_LENGTH:
        return f'Password must be at most {MAX_PASSWORD_LENGTH} characters long'
    return None


def parse_amount_cents(value):
    """Parse user input such as ``"12.5"`` into integer cents (``1250``).

    Returns ``None`` for anything that is not a positive amount with at most two
    decimal places (rejects ``"1e3"``, ``"NaN"``, ``"-5"``, ``"0.001"``, ``"0"``...).
    """
    if value is None:
        return None
    text = str(value).strip()
    if not AMOUNT_PATTERN.fullmatch(text):
        return None
    cents = int(Decimal(text) * 100)
    if cents <= 0 or cents > MAX_AMOUNT_CENTS:
        return None
    return cents


def format_cents(cents, grouping=True):
    """Format integer cents as ``"1,234.50"`` (or ``"1234.50"`` without grouping)."""
    cents = int(cents or 0)
    sign = '-' if cents < 0 else ''
    whole, fraction = divmod(abs(cents), 100)
    whole_text = f'{whole:,}' if grouping else str(whole)
    return f'{sign}{whole_text}.{fraction:02d}'
