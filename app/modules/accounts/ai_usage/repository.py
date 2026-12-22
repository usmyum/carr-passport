from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select

from app.modules.accounts.ai_usage.models import AiUsage
from app.shared.repository import BaseRepository


class AiUsageRepository(BaseRepository[AiUsage]):
    model = AiUsage

    async def count_by_feature_since(
        self,
        user_id: UUID,
        since: datetime,
    ) -> dict[str, int]:

        result = await self.db.execute(
            select(AiUsage.feature, func.count())
            .where(
                AiUsage.user_id == user_id,
                AiUsage.created_at >= since,
            )
            .group_by(AiUsage.feature)
        )

        return {feature: count for feature, count in result.all()}

    async def totals_by_month(self) -> list[tuple]:
        """(month, feature, model, calls, input tokens, output tokens), for
        the cost report. Across all users."""

        month = func.date_trunc("month", AiUsage.created_at)

        result = await self.db.execute(
            select(
                month,
                AiUsage.feature,
                AiUsage.model,
                func.count(),
                func.sum(AiUsage.input_tokens),
                func.sum(AiUsage.output_tokens),
            )
            .group_by(month, AiUsage.feature, AiUsage.model)
            .order_by(month, AiUsage.feature, AiUsage.model)
        )

        return [tuple(row) for row in result.all()]
