"""The eval harness's scoring and synthetic receipts. No model is called."""

import json

from app.shared.ai import ReceiptExtraction
from scripts.eval_receipts import field_correct, load_cases, make_synthetic, score_case


def extraction(**fields) -> ReceiptExtraction:
    blank = {
        "is_vehicle_receipt": True,
        "service_date": None,
        "odometer_km": None,
        "garage_name": None,
        "service_type": None,
        "summary": None,
        "total": None,
        "currency": None,
        "line_items": [],
        "warnings": [],
    }

    return ReceiptExtraction(**(blank | fields))


def test_field_rules():
    assert field_correct("total", 89.5, 89.499)
    assert not field_correct("total", 89.5, 89.0)

    assert field_correct("odometer_km", 48_250, 48_600)  # within 1%
    assert not field_correct("odometer_km", 48_250, 49_250)

    assert field_correct("currency", "GBP", "gbp")
    assert field_correct("garage_name", "Joe's Auto Shop", "JOE'S AUTO SHOP LTD")
    assert not field_correct("garage_name", "Joe's Auto Shop", "Kwik Fit")

    # null = should be blank: an invented value is wrong.
    assert field_correct("odometer_km", None, None)
    assert not field_correct("odometer_km", None, 12_000)
    assert not field_correct("total", 10.0, None)


def test_only_answered_fields_are_scored():
    scores = score_case(
        {"total": 89.5, "currency": "GBP"},
        extraction(total=89.5, currency="EUR", odometer_km=1),
    )

    assert scores == {"total": True, "currency": False}


def test_synthetic_receipts_come_with_answers(tmp_path):
    make_synthetic(tmp_path, 3)

    cases = load_cases(tmp_path)

    assert [case.name for case in cases] == [
        "synthetic-01",
        "synthetic-02",
        "synthetic-03",
    ]
    assert cases[0].path.read_bytes().startswith(b"%PDF")

    answers = json.loads((tmp_path / "synthetic-01.json").read_text())

    assert set(answers) >= {"service_date", "total", "currency", "garage_name"}
