"""Countries, currencies, locales, time zones and distance units.

Codes are stored, never names: ISO 3166-1 alpha-2 countries (`GB`),
ISO 4217 currencies (`USD`), BCP 47 locales (`en-GB`) and IANA time
zones (`Europe/London`). Clients turn them into names in the user's
language.

Distances are always km — in the DB and in the API. `distance_unit` is
only a display preference the client applies.
"""

from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any
from zoneinfo import available_timezones

import pycountry
from pydantic import AfterValidator, BaseModel, BeforeValidator, Field

# Computed once: `available_timezones()` reads the tz database from disk.
TIMEZONES = frozenset(available_timezones())


class DistanceUnit(StrEnum):
    KM = "km"
    MI = "mi"


def is_country(code: str) -> bool:
    return len(code) == 2 and pycountry.countries.get(alpha_2=code) is not None


def is_currency(code: str) -> bool:
    return len(code) == 3 and pycountry.currencies.get(alpha_3=code) is not None


def normalise_locale(value: str) -> str | None:
    """`en_gb` / `EN-gb` → `en-GB`. None if it isn't language[-REGION]."""

    parts = value.replace("_", "-").split("-")

    if len(parts) > 2:
        return None

    language = parts[0].lower()

    if len(language) == 2:
        known = pycountry.languages.get(alpha_2=language)
    elif len(language) == 3:
        known = pycountry.languages.get(alpha_3=language)
    else:
        known = None

    if known is None:
        return None

    if len(parts) == 1:
        return language

    region = parts[1].upper()

    return f"{language}-{region}" if is_country(region) else None


def _upper(value: Any) -> Any:
    return value.strip().upper() if isinstance(value, str) else value


def _check(test, what: str):
    def check(value: str) -> str:
        if not test(value):
            raise ValueError(f"Not a valid {what}: {value!r}")
        return value

    return check


def _check_locale(value: str) -> str:
    normalised = normalise_locale(value.strip())

    if normalised is None:
        raise ValueError(f"Not a valid locale (e.g. 'en-GB'): {value!r}")

    return normalised


CountryCode = Annotated[
    str,
    BeforeValidator(_upper),
    AfterValidator(_check(is_country, "ISO 3166 country code (e.g. 'GB')")),
    Field(examples=["GB"]),
]

CurrencyCode = Annotated[
    str,
    BeforeValidator(_upper),
    AfterValidator(_check(is_currency, "ISO 4217 currency code (e.g. 'USD')")),
    Field(examples=["USD"]),
]

Locale = Annotated[
    str,
    AfterValidator(_check_locale),
    Field(examples=["en-GB"]),
]

Timezone = Annotated[
    str,
    AfterValidator(_check(TIMEZONES.__contains__, "IANA time zone (e.g. 'Europe/London')")),
    Field(examples=["Europe/London"]),
]


class Money(BaseModel):
    currency: str
    amount: Decimal


def totals_by_currency(costs: Iterable[tuple[str, Decimal]]) -> list[Money]:
    """Amounts in different currencies can't be added together, so a
    total is one entry per currency, sorted by code."""

    totals: dict[str, Decimal] = defaultdict(Decimal)

    for currency, amount in costs:
        totals[currency] += amount

    return [
        Money(currency=currency, amount=totals[currency])
        for currency in sorted(totals)
    ]


KM_PER_MILE = 1.609344


def format_distance(km: int, unit: DistanceUnit | str) -> str:
    """A stored km value for people to read, in their unit: "12,000 km",
    "7,456 mi". Display only — never convert a value that gets saved."""

    if unit == DistanceUnit.MI:
        return f"{round(km / KM_PER_MILE):,} mi"

    return f"{km:,} km"
