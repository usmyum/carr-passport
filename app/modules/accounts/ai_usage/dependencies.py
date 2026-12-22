from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.database import get_db
from app.modules.accounts.ai_usage.repository import AiUsageRepository
from app.modules.accounts.ai_usage.service import AiAllowanceService


def get_ai_allowance_service(
    db: AsyncSession = Depends(get_db),
) -> AiAllowanceService:

    return AiAllowanceService(
        repository=AiUsageRepository(db),
        free_per_month=settings.free_ai_actions_per_month,
        pro_per_month=settings.pro_ai_actions_per_month,
    )
