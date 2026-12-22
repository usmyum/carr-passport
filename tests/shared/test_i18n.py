from decimal import Decimal

from app.shared.i18n import (
    Money,
    format_distance,
    normalise_locale,
    totals_by_currency,
)


def test_normalise_locale():
    assert normalise_locale("en") == "en"
    assert normalise_locale("en_gb") == "en-GB"
    assert normalise_locale("UR-pk") == "ur-PK"

    assert normalise_locale("zz") is None
    assert normalise_locale("en-XX") is None
    assert normalise_locale("en-GB-oxendict") is None


def test_totals_by_currency():
    totals = totals_by_currency([
        ("USD", Decimal("10.00")),
        ("EUR", Decimal("5.50")),
        ("USD", Decimal("2.25")),
    ])

    assert totals == [
        Money(currency="EUR", amount=Decimal("5.50")),
        Money(currency="USD", amount=Decimal("12.25")),
    ]

    assert totals_by_currency([]) == []


def test_format_distance():
    assert format_distance(12_000, "km") == "12,000 km"
    assert format_distance(16_093, "mi") == "10,000 mi"
