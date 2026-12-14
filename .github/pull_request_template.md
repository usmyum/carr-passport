## What

<!-- One or two sentences: what does this change? -->

## Why

<!-- The problem it solves or the decision behind it. Link issues if any. -->

## How it was tested

<!-- New/updated tests, manual checks. -->

## Heads-up for reviewers

<!-- Delete what doesn't apply. -->
- [ ] Breaking API change (response shape, removed field, new required field)
- [ ] Database migration (checked upgrade **and** downgrade)
- [ ] New environment variable (added to `.env.example`)
- [ ] New dependency (added to `requirements.txt`)

## Checklist

- [ ] `ruff check .` passes
- [ ] `pytest` passes
- [ ] Follows the conventions in `CLAUDE.md` (router → service → repository)
- [ ] README / docs updated if behaviour changed
