from uuid import UUID

from app.modules.accounts.billing.models import StripeEvent, Subscription
from app.shared.repository import BaseRepository


class SubscriptionRepository(BaseRepository[Subscription]):
    model = Subscription

    async def get_for_user(self, user_id: UUID) -> Subscription | None:
        return await self.find_one(Subscription.user_id == user_id)

    async def get_by_customer(self, customer_id: str) -> Subscription | None:
        return await self.find_one(Subscription.stripe_customer_id == customer_id)


class StripeEventRepository(BaseRepository[StripeEvent]):
    model = StripeEvent
