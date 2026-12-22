from fastapi import APIRouter, Depends

from app.modules.accounts.ai_usage.dependencies import get_ai_allowance_service
from app.modules.accounts.ai_usage.schemas import AiUsageResponse
from app.modules.accounts.ai_usage.service import AiAllowanceService
from app.modules.accounts.users.dependencies import CurrentUser

router = APIRouter(
    prefix="/ai",
    tags=["AI"],
)


@router.get(
    "/usage",
    response_model=AiUsageResponse,
    summary="Your AI allowance this month (all AI features share it)",
)
async def get_ai_usage(
    current_user: CurrentUser,
    service: AiAllowanceService = Depends(get_ai_allowance_service),
):
    allowance = await service.allowance(current_user)

    return AiUsageResponse(
        plan=current_user.plan,
        used=allowance.used,
        limit=allowance.limit,
        resets_at=allowance.resets_at,
        by_feature=allowance.by_feature,
    )
