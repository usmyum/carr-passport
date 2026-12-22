"""What AI costs: calls and tokens per month, feature and model, across all
users. With AI_PRICE_INPUT_PER_MTOK / AI_PRICE_OUTPUT_PER_MTOK set (USD per
million tokens, from Anthropic's pricing page) it adds the cost.

    docker compose exec api python -m scripts.ai_usage_report

Scans from before tokens were recorded count as calls, with no tokens.
"""

import asyncio
from decimal import Decimal

from app.core.config import settings
from app.db import models  # noqa: F401  — registers every table
from app.db.database import AsyncSessionLocal
from app.modules.accounts.ai_usage.dependencies import get_ai_allowance_service

MILLION = Decimal(1_000_000)


def cost(input_tokens: int, output_tokens: int) -> str:
    if settings.ai_price_input_per_mtok is None or settings.ai_price_output_per_mtok is None:
        return "-"

    usd = (
        input_tokens * settings.ai_price_input_per_mtok
        + output_tokens * settings.ai_price_output_per_mtok
    ) / MILLION

    return f"${usd:,.2f}"


async def main() -> None:
    async with AsyncSessionLocal() as db:
        rows = await get_ai_allowance_service(db).monthly_totals()

    if not rows:
        print("No AI calls yet.")
        return

    header = (
        f"{'month':<8} {'feature':<16} {'model':<22} {'calls':>7} "
        f"{'in tok':>11} {'out tok':>10} {'cost':>10}"
    )
    print(header)
    print("-" * len(header))

    for month, feature, model, calls, input_tokens, output_tokens in rows:
        input_tokens, output_tokens = input_tokens or 0, output_tokens or 0
        print(
            f"{month:%Y-%m}  {feature:<16} {model:<22} {calls:>7,} "
            f"{input_tokens:>11,} {output_tokens:>10,} {cost(input_tokens, output_tokens):>10}"
        )

    if cost(0, 0) == "-":
        print("\nSet AI_PRICE_INPUT_PER_MTOK and AI_PRICE_OUTPUT_PER_MTOK to see costs.")


if __name__ == "__main__":
    asyncio.run(main())
