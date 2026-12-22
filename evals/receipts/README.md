# Receipt reader evals

How accurate is receipt scanning, and did a prompt or model change make it
better or worse? `scripts/eval_receipts.py` runs the real reader over the
receipts in `cases/` and scores each field against the answers you wrote.

```bash
docker compose exec api python -m scripts.eval_receipts --synthetic 10   # quick check, generated receipts
docker compose exec api python -m scripts.eval_receipts                  # everything in cases/
docker compose exec api python -m scripts.eval_receipts --model claude-opus-5-5
```

It calls Claude (needs `ANTHROPIC_API_KEY`), so each run costs a little;
the token totals are printed at the end.

## ⚠️ Never commit real receipts

`cases/` and `results/` are git-ignored. Real receipts carry names,
addresses, number plates and sometimes card digits, and this repo is public.

## Adding a case

Put the photo or PDF in `cases/`, and next to it a JSON file with the same
name holding the right answers:

```
cases/kwikfit-brakes.jpg
cases/kwikfit-brakes.json
```

```json
{
  "is_vehicle_receipt": true,
  "service_date": "2026-03-14",
  "odometer_km": 48250,
  "total": 289.99,
  "currency": "GBP",
  "garage_name": "Kwik Fit",
  "service_type": "Brakes"
}
```

Only the fields you list are scored, and `null` means "should be blank"
(this catches the model inventing a value). Scoring:

| Field | Right when |
|---|---|
| `service_date`, `currency`, `is_vehicle_receipt` | exactly equal |
| `total` | within 0.01 |
| `odometer_km` | within 1% (km on the receipt, or miles converted) |
| `garage_name`, `service_type` | the same words, ignoring case and punctuation, or close |

Worth including: blurry, crumpled and angled photos, receipts in miles,
non-English receipts, multi-page PDFs, and things that *aren't* vehicle
receipts (`{"is_vehicle_receipt": false}`). Twenty or thirty varied real
receipts tell you far more than a hundred synthetic ones.
