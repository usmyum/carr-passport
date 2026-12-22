"""Facts about a shared history that a buyer would want pointed out.

Plain code, no AI: these are the same every time, cost nothing, and are
shown on every shared history. The AI summary (if the owner asks for one)
is written from these facts, so it can't claim anything they don't say.
"""

from datetime import date
from itertools import pairwise

from app.modules.owner.shares.schemas import (
    HistoryChecks,
    PublicMileageReading,
    PublicServiceRecord,
)

# A gap between services longer than this is pointed out.
GAP_MONTHS = 18


def months_between(earlier: date, later: date) -> int:
    return (later.year - earlier.year) * 12 + later.month - earlier.month


def check_history(
    records: list[PublicServiceRecord],
    readings: list[PublicMileageReading],
    today: date,
) -> HistoryChecks:
    """`records` newest first and `readings` oldest first, as the public
    history lists them."""

    flags: list[str] = []
    oldest_first = sorted(records, key=lambda r: r.service_date)

    if not records:
        flags.append("No service records yet.")

    for earlier, later in pairwise(oldest_first):
        gap = months_between(earlier.service_date, later.service_date)

        if gap > GAP_MONTHS:
            flags.append(
                f"No service records between {earlier.service_date:%b %Y} and "
                f"{later.service_date:%b %Y} ({gap} months)."
            )

    if oldest_first:
        since_last = months_between(oldest_first[-1].service_date, today)

        if since_last > GAP_MONTHS:
            flags.append(f"The last service record is {since_last} months old.")

    for earlier, later in pairwise(readings):
        if later.odometer < earlier.odometer:
            flags.append(
                f"The odometer went down from {earlier.odometer:,} km "
                f"({earlier.recorded_on}) to {later.odometer:,} km "
                f"({later.recorded_on})."
            )

    with_receipts = sum(1 for r in records if r.receipt_count > 0)
    with_garage = sum(1 for r in records if r.garage)

    if records and with_receipts == 0:
        flags.append("None of the records has a receipt attached.")

    return HistoryChecks(
        record_count=len(records),
        first_service=oldest_first[0].service_date if records else None,
        last_service=oldest_first[-1].service_date if records else None,
        records_with_receipts=with_receipts,
        records_with_garage=with_garage,
        average_km_per_year=_km_per_year(readings),
        flags=flags,
    )


def _km_per_year(readings: list[PublicMileageReading]) -> int | None:
    """Over the whole span of readings; None if it's under six months."""

    if len(readings) < 2:
        return None

    first, last = readings[0], readings[-1]
    days = (last.recorded_on - first.recorded_on).days

    if days < 182:
        return None

    return round((last.odometer - first.odometer) * 365 / days)
