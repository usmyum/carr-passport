from dataclasses import dataclass
from datetime import UTC, datetime

from app.modules.accounts.ai_usage.models import AiFeature, AiUsage
from app.modules.accounts.ai_usage.repository import AiUsageRepository
from app.modules.accounts.users.models import User, UserPlan
from app.shared.ai import AiCallUsage
from app.shared.exceptions import PaymentRequiredException


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def next_month_start(now: datetime) -> datetime:
    start = month_start(now)

    if start.month == 12:
        return start.replace(year=start.year + 1, month=1)

    return start.replace(month=start.month + 1)


@dataclass(frozen=True)
class AiAllowance:
    used: int
    limit: int | None
    resets_at: datetime
    by_feature: dict[str, int]

    @property
    def exhausted(self) -> bool:
        return self.limit is not None and self.used >= self.limit


class AiAllowanceService:
    """Every AI feature draws on one monthly allowance per user.

    Features call `ensure_available` before calling the AI (so refused
    requests cost nothing) and `record` after a call that worked (so a
    failed one doesn't count).
    """

    def __init__(
        self,
        repository: AiUsageRepository,
        free_per_month: int,
        pro_per_month: int | None,
    ):
        self.repository = repository
        self.free_per_month = free_per_month
        self.pro_per_month = pro_per_month

    async def allowance(self, user: User) -> AiAllowance:

        now = datetime.now(UTC)

        by_feature = await self.repository.count_by_feature_since(
            user.id,
            month_start(now),
        )

        return AiAllowance(
            used=sum(by_feature.values()),
            limit=self._limit_for(user),
            resets_at=next_month_start(now),
            by_feature=by_feature,
        )

    async def ensure_available(self, user: User) -> None:

        allowance = await self.allowance(user)

        if not allowance.exhausted:
            return

        resets = f"{allowance.resets_at.day} {allowance.resets_at:%B}"

        if user.plan == UserPlan.PRO:
            raise PaymentRequiredException(
                f"You've used this month's {allowance.limit} AI actions. "
                f"They reset on {resets}."
            )

        raise PaymentRequiredException(
            f"You've used your {allowance.limit} free AI actions this month. "
            f"Upgrade to Pro for more, or wait until {resets}."
        )

    async def record(
        self,
        user: User,
        feature: AiFeature,
        usage: AiCallUsage,
    ) -> AiUsage:

        return await self.repository.create(
            AiUsage(
                user_id=user.id,
                feature=feature,
                model=usage.model,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
            )
        )

    async def monthly_totals(self) -> list[tuple]:
        """(month, feature, model, calls, input tokens, output tokens)."""

        return await self.repository.totals_by_month()

    def _limit_for(self, user: User) -> int | None:

        if user.plan == UserPlan.PRO:
            return self.pro_per_month

        return self.free_per_month
