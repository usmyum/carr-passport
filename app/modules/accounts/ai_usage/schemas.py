from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class AiUsageResponse(BaseModel):
    plan: Literal["free", "pro"]
    used: int = Field(description="AI actions this calendar month (UTC), all features")
    limit: int | None = Field(description="null = unlimited")
    resets_at: datetime
    by_feature: dict[str, int] = Field(
        description='This month\'s actions per feature, e.g. {"receipt_scan": 3}',
    )
