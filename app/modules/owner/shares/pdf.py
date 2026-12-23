"""Render the public history as a PDF a buyer can download or print."""

import unicodedata
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace

from app.modules.owner.shares.schemas import PublicHistory

# Noto (SIL Open Font License, see app/assets/fonts/OFL.txt): Noto Sans for
# Latin, Greek and Cyrillic, Noto Sans Arabic as the fallback for Arabic and
# Urdu. Text shaping joins Arabic letters and lays right-to-left text out
# correctly. Scripts neither covers (CJK, Devanagari…) would need another
# fallback font added here.
FONTS = Path(__file__).resolve().parents[3] / "assets" / "fonts"
FONT = "Noto"


def _new_pdf() -> FPDF:
    pdf = FPDF()

    pdf.add_font(FONT, "", FONTS / "NotoSans-Regular.ttf")
    pdf.add_font(FONT, "B", FONTS / "NotoSans-Bold.ttf")
    pdf.add_font(FONT, "I", FONTS / "NotoSans-Italic.ttf")
    pdf.add_font("NotoArabic", "", FONTS / "NotoSansArabic-Regular.ttf")
    pdf.add_font("NotoArabic", "B", FONTS / "NotoSansArabic-Bold.ttf")

    pdf.set_fallback_fonts(["NotoArabic"], exact_match=False)
    pdf.set_text_shaping(True)

    return pdf


def _text(value: object) -> str:
    return "" if value is None else str(value)


def _has_rtl(text: str) -> bool:
    """Any Arabic-script or Hebrew letters?"""

    return any(unicodedata.bidirectional(char) in ("R", "AL") for char in text)


def _left_to_right(text: str) -> str:
    """Keep English text in reading order inside a right-to-left cell, where
    the whole cell runs right to left: a left-to-right isolate (LRI … PDI)."""

    return f"\u2066{text}\u2069"


def _km(value: int | None) -> str:
    return f"{value:,} km" if value is not None else "-"


def _money(amount: Decimal | None, currency: str | None) -> str:
    """`USD 1,250.00` — the code rather than a symbol, since `$` alone
    could be any of a dozen dollars."""

    return f"{currency} {amount:,.2f}" if amount is not None else "-"


def _registration(vehicle) -> str:
    if not vehicle.registration_number:
        return "-"

    if vehicle.registration_country:
        return f"{vehicle.registration_number} ({vehicle.registration_country})"

    return vehicle.registration_number


def render_history_pdf(history: PublicHistory) -> bytes:

    vehicle = history.vehicle

    pdf = _new_pdf()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font(FONT, "B", 18)
    pdf.cell(0, 10, _text(f"Vehicle history: {vehicle.name}"), new_x="LMARGIN", new_y="NEXT")

    pdf.set_font(FONT, "", 10)

    for label, value in (
        ("VIN", vehicle.vin),
        ("Registration", _registration(vehicle)),
        ("Current mileage", _km(vehicle.current_mileage)),
        ("Owners", vehicle.owner_count),
        (
            "Service records",
            f"{history.checks.record_count} "
            f"({history.checks.records_with_receipts} with receipts, "
            f"{history.checks.records_with_garage} from a named garage)",
        ),
        ("Average per year", _km(history.checks.average_km_per_year)),
        (
            "Total spent on recorded work",
            ", ".join(_money(t.amount, t.currency) for t in history.total_spend) or "-",
        ),
        ("Generated", history.generated_at.strftime("%Y-%m-%d %H:%M UTC")),
    ):
        pdf.cell(55, 6, _text(label))
        pdf.cell(0, 6, _text(value), new_x="LMARGIN", new_y="NEXT")

    if history.summary:
        pdf.ln(4)
        pdf.set_font(FONT, "B", 13)
        pdf.cell(0, 8, "Summary", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(FONT, "", 10)
        pdf.multi_cell(0, 5, _text(history.summary.text), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(FONT, "I", 8)
        pdf.multi_cell(0, 4, _text(history.summary.note), new_x="LMARGIN", new_y="NEXT")

    checks = history.checks

    if checks.flags:
        pdf.ln(4)
        pdf.set_font(FONT, "B", 13)
        pdf.cell(0, 8, "Worth asking about", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(FONT, "", 10)

        for flag in checks.flags:
            pdf.multi_cell(0, 5, _text(f"- {flag}"), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(4)
    pdf.set_font(FONT, "B", 13)
    pdf.cell(0, 8, "Service history", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(FONT, "", 9)

    if history.service_records:
        with pdf.table(
            col_widths=(22, 22, 25, 56, 32, 28),
            headings_style=FontFace(emphasis="BOLD"),
            text_align=("LEFT", "RIGHT", "LEFT", "LEFT", "LEFT", "RIGHT"),
        ) as table:
            table.row(["Date", "Odometer", "Type", "Work done", "Garage", "Cost"])

            for record in history.service_records:
                work = record.description

                if record.receipt_count:
                    plural = "s" if record.receipt_count > 1 else ""
                    note = f"({record.receipt_count} receipt{plural} on file)"
                    work += f"\n{_left_to_right(note) if _has_rtl(work) else note}"

                table.row([
                    record.service_date.isoformat(),
                    _km(record.odometer_reading),
                    _text(record.service_type or "-"),
                    _text(work),
                    _text(record.garage or "-"),
                    _money(record.cost, record.currency),
                ])
    else:
        pdf.cell(0, 6, "No service records yet.", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(4)
    pdf.set_font(FONT, "B", 13)
    pdf.cell(0, 8, "Odometer readings", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(FONT, "", 9)

    if history.mileage:
        with pdf.table(
            col_widths=(40, 40),
            width=80,
            align="LEFT",
            headings_style=FontFace(emphasis="BOLD"),
            text_align=("LEFT", "RIGHT"),
        ) as table:
            table.row(["Date", "Odometer"])

            for reading in history.mileage:
                table.row([reading.recorded_on.isoformat(), _km(reading.odometer)])
    else:
        pdf.cell(0, 6, "No readings yet.", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(6)
    pdf.set_font(FONT, "I", 8)
    pdf.multi_cell(0, 4, _text(history.disclaimer))

    return bytes(pdf.output())
