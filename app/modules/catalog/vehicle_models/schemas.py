from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class VehicleModelCreate(BaseModel):
    name: str = Field(
        min_length=1,
        max_length=100,
    )


class VehicleModelUpdate(BaseModel):
    name: str = Field(
        min_length=1,
        max_length=100,
    )


class VehicleModelResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    make_id: UUID
    name: str
    slug: str
    created_at: datetime
    updated_at: datetime