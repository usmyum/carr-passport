"""The shared-history PDF renders any language, not only Latin-1."""

import re
from datetime import UTC, date, datetime

from app.modules.owner.shares.checks import check_history
from app.modules.owner.shares.pdf import render_history_pdf
from app.modules.owner.shares.schemas import (
    PublicHistory,
    PublicServiceRecord,
    PublicVehicle,
)

DESCRIPTIONS = [
    "Wymiana oleju i filtra, łożysko koła",  # Polish
    "تیل اور فلٹر کی تبدیلی",  # Urdu
    "تغيير الزيت والفلتر",  # Arabic
    "Замена масла",  # Russian
    "Inspection — €120 “annual”",  # typographic characters
]


def history() -> PublicHistory:
    records = [
        PublicServiceRecord(
            service_date=date(2026, 3, 1),
            odometer_reading=None,
            service_type=None,
            description=description,
            cost=None,
            currency=None,
            garage="Garage Łódź",
            receipt_count=1,
        )
        for description in DESCRIPTIONS
    ]

    return PublicHistory(
        vehicle=PublicVehicle(
            name="2019 Škoda Octavia",
            year=2019,
            make="Škoda",
            model="Octavia",
            vin="TMBJJ7NE0K0123456",
            registration_number=None,
            registration_country=None,
            current_mileage=None,
            owner_count=1,
        ),
        service_records=records,
        mileage=[],
        total_spend=[],
        checks=check_history(records, [], date(2026, 6, 1)),
        summary=None,
        generated_at=datetime.now(UTC),
        link_expires_at=datetime.now(UTC),
    )


def test_pdf_embeds_fonts_for_every_script():
    content = render_history_pdf(history())

    assert content.startswith(b"%PDF")
    # Latin/Cyrillic from Noto Sans, Arabic script from the fallback (both
    # embedded as subsets, e.g. "/BaseFont /MPDFAA+NotoSansArabic").
    fonts = set(re.findall(rb"/BaseFont\s*/\w+\+(\w+)", content))

    assert {b"NotoSans", b"NotoSansArabic"} <= fonts
