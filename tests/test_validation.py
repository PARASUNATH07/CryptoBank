import pytest

from cryptobank.validation import format_cents, parse_amount_cents, password_error, valid_username


@pytest.mark.parametrize('text, cents', [
    ('1', 100), ('10.5', 1050), ('10.50', 1050), ('0.01', 1), ('0.10', 10), ('12.34', 1234),
    (' 7 ', 700), ('1000000000', 100_000_000_000),
])
def test_parse_amount_accepts_valid_input(text, cents):
    assert parse_amount_cents(text) == cents


@pytest.mark.parametrize('text', [
    None, '', ' ', '0', '0.00', '-5', '+5', '1e3', 'NaN', 'inf', '0.001', '1.234', '.5', '5.', '1,000',
    '١٢٣',  # non-ASCII digits
    '1000000001', '99999999999', 'abc', '1 2',
])
def test_parse_amount_rejects_invalid_input(text):
    assert parse_amount_cents(text) is None


def test_decimal_cents_have_no_float_error():
    # 0.1 + 0.2 != 0.3 in floating point, but exact in integer cents.
    assert parse_amount_cents('0.1') + parse_amount_cents('0.2') == parse_amount_cents('0.3')


@pytest.mark.parametrize('cents, expected, grouping', [
    (0, '0.00', True), (5, '0.05', True), (1250, '12.50', True), (123456789, '1,234,567.89', True),
    (123456789, '1234567.89', False),
])
def test_format_cents(cents, expected, grouping):
    assert format_cents(cents, grouping=grouping) == expected


@pytest.mark.parametrize('name, ok', [('abc', True), ('a_b_9', True), ('ab', False), ('a' * 33, False),
                                      ('bad name', False), ('bad-name', False), ('', False), (None, False)])
def test_valid_username(name, ok):
    assert valid_username(name) is ok


def test_password_error():
    assert password_error('short') is not None
    assert password_error('x' * 129) is not None
    assert password_error('long-enough') is None
