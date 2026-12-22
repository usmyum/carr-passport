from sqlalchemy import func

from app.modules.history.garages.models import Garage
from app.shared.repository import BaseRepository


class GarageRepository(BaseRepository[Garage]):
    model = Garage

    async def get_by_name(self, name: str) -> Garage | None:
        return await self.find_one(Garage.name == name)

    async def find_by_name_ignoring_case(self, name: str) -> Garage | None:
        return await self.find_one(func.lower(Garage.name) == name.strip().lower())

    async def get_all(self) -> list[Garage]:
        return await self.list(order_by=Garage.name)
