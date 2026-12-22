"""How well does the receipt reader read? Runs the real reader (it calls
Claude, so it needs ANTHROPIC_API_KEY and costs a little) over a folder of
receipts with known answers, and scores each field.

    docker compose exec api python -m scripts.eval_receipts
    docker compose exec api python -m scripts.eval_receipts --synthetic 10
    docker compose exec api python -m scripts.eval_receipts --model claude-opus-5-5

A case is a file plus a JSON file of the same name with the answers:

    evals/receipts/cases/joes-oil-change.jpg
    evals/receipts/cases/joes-oil-change.json
        {"service_date": "2026-03-14", "total": 89.5, "currency": "GBP"}

Only the fields in the JSON are scored; `null` means "should be blank".
`--synthetic N` first writes N generated PDF receipts (with answers) into
the cases folder, for a quick check without real ones. Results are saved to
`evals/receipts/results/`. Both folders are git-ignored: real receipts
carry names and addresses and the repo is public. See evals/receipts/README.md.
"""

import argparse
import asyncio
import json
import mimetypes
import random
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from faker import Faker
from fpdf import FPDF

from app.core.config import settings
from app.shared.ai import ClaudeReceiptReader, ReceiptExtraction
from app.shared.exceptions import AiException

EVALS = Path(__file__).resolve().parent.parent / "evals" / "receipts"
CASES = EVALS / "cases"
RESULTS = EVALS / "results"

FIELDS = (
    "is_vehicle_receipt",
    "service_date",
    "odometer_km",
    "total",
    "currency",
    "garage_name",
    "service_type",
)

FILE_TYPES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".pdf"}


# ---- scoring ------------------------------------------------------------------

def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _similar(a: str, b: str) -> bool:
    a, b = _normalise(a), _normalise(b)

    return a == b or a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.8


def field_correct(name: str, expected, actual) -> bool:
    """Is `actual` (what the model read) right for `expected`?"""

    if expected is None or actual is None:
        return expected is None and actual is None

    match name:
        case "total":
            return abs(float(expected) - float(actual)) < 0.01
        case "odometer_km":
            # Miles converted to km may round a little differently.
            return abs(int(expected) - int(actual)) <= max(1, int(expected) * 0.01)
        case "currency":
            return str(expected).upper() == str(actual).upper()
        case "garage_name" | "service_type":
            return _similar(str(expected), str(actual))
        case _:
            return expected == actual


def score_case(expected: dict, extraction: ReceiptExtraction) -> dict[str, bool]:
    """{field: correct} for each field the case has an answer for."""

    read = extraction.model_dump()

    return {
        name: field_correct(name, expected[name], read[name])
        for name in FIELDS
        if name in expected
    }


# ---- cases --------------------------------------------------------------------

@dataclass
class Case:
    name: str
    path: Path
    expected: dict


def load_cases(folder: Path) -> list[Case]:
    cases = []

    for path in sorted(folder.iterdir()):
        answers = path.with_suffix(".json")

        if path.suffix.lower() in FILE_TYPES and answers.exists():
            cases.append(Case(path.stem, path, json.loads(answers.read_text())))

    return cases


def make_synthetic(folder: Path, count: int, seed: int = 1) -> None:
    """Write `count` generated PDF receipts, with their answers, into
    `folder`. Some quote the odometer in miles, to check the conversion."""

    fake = Faker()
    Faker.seed(seed)
    rng = random.Random(seed)
    folder.mkdir(parents=True, exist_ok=True)

    services = {
        "Oil change": [("Engine oil 5W-30", 45), ("Oil filter", 12), ("Labour", 30)],
        "Brakes": [("Front brake pads", 80), ("Brake discs (pair)", 120), ("Labour", 90)],
        "Tyres": [("Tyre 205/55 R16", 85), ("Tyre 205/55 R16", 85), ("Fitting", 20)],
        "Battery": [("12V battery 70Ah", 110), ("Labour", 15)],
    }
    currencies = [("GBP", "£"), ("EUR", "EUR "), ("USD", "$")]

    for number in range(1, count + 1):
        service_type, lines = rng.choice(list(services.items()))
        currency, symbol = rng.choice(currencies)
        garage = f"{fake.last_name()} Motors"
        day = date(2026, 1, 1) + timedelta(days=rng.randrange(300))
        km = rng.randrange(10_000, 180_000)
        in_miles = rng.random() < 0.3
        total = round(sum(amount for _, amount in lines) * 1.2, 2)

        pdf = FPDF()
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 16)
        pdf.cell(0, 10, garage, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", size=10)
        pdf.cell(0, 6, fake.address().replace("\n", ", "), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)
        pdf.cell(0, 6, f"Invoice #{rng.randrange(1000, 9999)}   Date: {day:%d %b %Y}",
                 new_x="LMARGIN", new_y="NEXT")
        mileage = f"{round(km / 1.609344):,} miles" if in_miles else f"{km:,} km"
        pdf.cell(0, 6, f"Vehicle: {fake.license_plate()}   Mileage: {mileage}",
                 new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)

        for description, amount in lines:
            pdf.cell(140, 6, description)
            pdf.cell(0, 6, f"{symbol}{amount:.2f}", new_x="LMARGIN", new_y="NEXT")

        pdf.cell(140, 6, "VAT 20%")
        pdf.cell(0, 6, f"{symbol}{total - total / 1.2:.2f}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(140, 8, "TOTAL")
        pdf.cell(0, 8, f"{symbol}{total:.2f}", new_x="LMARGIN", new_y="NEXT")

        name = f"synthetic-{number:02d}"
        pdf.output(str(folder / f"{name}.pdf"))
        (folder / f"{name}.json").write_text(json.dumps({
            "is_vehicle_receipt": True,
            "service_date": day.isoformat(),
            "odometer_km": round(round(km / 1.609344) * 1.609344) if in_miles else km,
            "total": total,
            "currency": currency,
            "garage_name": garage,
            "service_type": service_type,
        }, indent=2))


# ---- running ------------------------------------------------------------------

@dataclass
class Outcome:
    case: str
    fields: dict[str, bool] = field(default_factory=dict)
    error: str | None = None
    seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0


async def run_case(reader: ClaudeReceiptReader, case: Case) -> Outcome:
    content_type = mimetypes.guess_type(case.path.name)[0] or "application/octet-stream"
    if case.path.suffix.lower() == ".heic":
        content_type = "image/heic"

    started = time.monotonic()

    try:
        result = await reader.read(case.path.read_bytes(), content_type)
    except AiException as exc:
        return Outcome(case.name, error=str(exc), seconds=time.monotonic() - started)

    return Outcome(
        case.name,
        fields=score_case(case.expected, result.output),
        seconds=time.monotonic() - started,
        input_tokens=result.usage.input_tokens,
        output_tokens=result.usage.output_tokens,
    )


def report(outcomes: list[Outcome], model: str) -> dict:
    per_field = {
        name: [o.fields[name] for o in outcomes if name in o.fields]
        for name in FIELDS
    }
    scored = [ok for o in outcomes for ok in o.fields.values()]

    print(f"\nModel: {model}   cases: {len(outcomes)}\n")

    for outcome in outcomes:
        if outcome.error:
            print(f"  ✗ {outcome.case}: {outcome.error}")
            continue

        wrong = [name for name, ok in outcome.fields.items() if not ok]
        mark = "✓" if not wrong else "✗"
        print(f"  {mark} {outcome.case}" + (f"  wrong: {', '.join(wrong)}" if wrong else ""))

    print("\nPer field:")
    for name, results in per_field.items():
        if results:
            right, total = sum(results), len(results)
            print(f"  {name:<20} {right:>3}/{total:<3} {right / total:6.0%}")

    accuracy = sum(scored) / len(scored) if scored else 0.0
    perfect = sum(1 for o in outcomes if o.fields and all(o.fields.values()))
    print(f"\nFields right: {accuracy:.0%}   receipts fully right: {perfect}/{len(outcomes)}")
    print(
        f"Tokens: {sum(o.input_tokens for o in outcomes):,} in, "
        f"{sum(o.output_tokens for o in outcomes):,} out   "
        f"avg {sum(o.seconds for o in outcomes) / max(len(outcomes), 1):.1f}s per receipt"
    )

    return {
        "model": model,
        "ran_at": datetime.now(UTC).isoformat(),
        "field_accuracy": accuracy,
        "per_field": {n: sum(r) / len(r) for n, r in per_field.items() if r},
        "outcomes": [o.__dict__ for o in outcomes],
    }


async def main(model: str, synthetic: int, concurrency: int) -> None:
    if synthetic:
        make_synthetic(CASES, synthetic)
        print(f"Wrote {synthetic} synthetic receipts to {CASES}")

    if not CASES.exists() or not (cases := load_cases(CASES)):
        raise SystemExit(
            f"No cases in {CASES}. Add receipts with answers (see "
            "evals/receipts/README.md), or run with --synthetic 10."
        )

    if not settings.anthropic_api_key:
        raise SystemExit("Set ANTHROPIC_API_KEY in .env: the eval calls the real model.")

    reader = ClaudeReceiptReader(api_key=settings.anthropic_api_key, model=model)
    limit = asyncio.Semaphore(concurrency)

    async def bounded(case: Case) -> Outcome:
        async with limit:
            return await run_case(reader, case)

    outcomes = await asyncio.gather(*(bounded(case) for case in cases))
    summary = report(list(outcomes), model)

    RESULTS.mkdir(parents=True, exist_ok=True)
    path = RESULTS / f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{model}.json"
    path.write_text(json.dumps(summary, indent=2))
    print(f"Saved {path.relative_to(EVALS.parent.parent)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=settings.ai_model)
    parser.add_argument("--synthetic", type=int, default=0, metavar="N")
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()

    asyncio.run(main(args.model, args.synthetic, args.concurrency))
