from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.shared.due import DueStatus
from app.shared.i18n import Money


class DueItem(BaseModel):
    """A reminder that's due, or a document that's expiring."""

    type: Literal["reminder", "document"]
    id: UUID
    vehicle_id: UUID
    vehicle_name: str
    title: str
    due_on: date | None
    due_mileage: int | None
    status: DueStatus


class LastService(BaseModel):
    id: UUID
    service_date: date
    description: str


class DashboardVehicle(BaseModel):
    id: UUID
    name: str = Field(description='e.g. "2019 Toyota Corolla"')
    registration_number: str | None
    current_mileage: int | None
    last_service: LastService | None
    total_spend: list[Money] = Field(
        description="Costs on service records you added, one total per currency",
    )
    overdue_count: int
    due_soon_count: int


class DashboardResponse(BaseModel):
    vehicle_count: int
    total_spend: list[Money] = Field(description="One total per currency")

    due: list[DueItem] = Field(
        description="Overdue and due-soon items across all your vehicles, "
        "most urgent first",
    )

    vehicles: list[DashboardVehicle]
