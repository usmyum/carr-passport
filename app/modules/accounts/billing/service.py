import logging
from uuid import UUID

from app.core.config import settings
from app.modules.accounts.billing.emails import (
    payment_failed_email,
    pro_ended_email,
    welcome_to_pro_email,
)
from app.modules.accounts.billing.models import StripeEvent, Subscription
from app.modules.accounts.billing.repository import StripeEventRepository, SubscriptionRepository
from app.modules.accounts.users.models import User, UserPlan
from app.modules.accounts.users.repository import UserRepository
from app.shared.email import Email, EmailSender
from app.shared.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ServiceUnavailableException,
)
from app.shared.payments import PaymentProvider, SubscriptionState

logger = logging.getLogger(__name__)

# Stripe statuses that keep Pro. `past_due` is included on purpose: Stripe
# retries a failed card for a while, and the user keeps Pro until it gives
# up and cancels (→ `canceled` / `unpaid`).
PRO_STATUSES = {"active", "trialing", "past_due"}


def interval_for(price_id: str | None) -> str | None:
    prices = {
        settings.stripe_price_monthly: "month",
        settings.stripe_price_yearly: "year",
    }

    return prices.get(price_id) if price_id else None


class BillingService:
    """Upgrading, managing and syncing subscriptions.

    The provider is passed per call (like the receipt reader): only the
    calls that talk to Stripe need it, so `get_subscription` keeps working
    when billing is switched off.
    """

    def __init__(
        self,
        repository: SubscriptionRepository,
        event_repository: StripeEventRepository,
        user_repository: UserRepository,
        email_sender: EmailSender,
    ):
        self.repository = repository
        self.event_repository = event_repository
        self.user_repository = user_repository
        self.email_sender = email_sender

    # ---- the user's side ----------------------------------------------------

    async def create_checkout_url(
        self,
        user: User,
        interval: str,
        provider: PaymentProvider,
    ) -> str:

        # Invoices and "payment failed" emails go to this address.
        if not user.is_email_verified:
            raise ForbiddenException("Verify your email address before subscribing")

        price_id = (
            settings.stripe_price_monthly
            if interval == "month"
            else settings.stripe_price_yearly
        )

        if not price_id:
            raise ServiceUnavailableException(
                f"The {interval}ly price isn't configured on this server"
            )

        subscription = await self.repository.get_for_user(user.id)

        if subscription and subscription.status in PRO_STATUSES:
            raise ConflictException(
                "You're already on Pro. Manage your subscription in the billing portal."
            )

        if not subscription:
            customer_id = await provider.create_customer(user.email, user.id)
            subscription = await self.repository.create(
                Subscription(user_id=user.id, stripe_customer_id=customer_id)
            )

        return await provider.create_checkout_url(
            customer_id=subscription.stripe_customer_id,
            price_id=price_id,
            user_id=user.id,
            success_url=f"{settings.frontend_url}/billing/success",
            cancel_url=f"{settings.frontend_url}/billing",
        )

    async def create_portal_url(self, user: User, provider: PaymentProvider) -> str:

        subscription = await self.repository.get_for_user(user.id)

        if not subscription:
            raise NotFoundException("You don't have a billing account yet")

        return await provider.create_portal_url(
            subscription.stripe_customer_id,
            return_url=f"{settings.frontend_url}/billing",
        )

    async def get_subscription(self, user: User) -> Subscription | None:
        return await self.repository.get_for_user(user.id)

    # ---- Stripe's side ------------------------------------------------------

    async def handle_webhook(
        self,
        payload: bytes,
        signature: str | None,
        provider: PaymentProvider,
    ) -> None:

        event = provider.parse_webhook(payload, signature)

        if await self.event_repository.get_by_id(event.id):
            return

        data = event.object

        if event.type == "checkout.session.completed" and data.get("subscription"):
            await self._sync(
                await provider.get_subscription(data["subscription"]),
                user_id_hint=data.get("client_reference_id"),
            )

        elif event.type in (
            "customer.subscription.created",
            "customer.subscription.updated",
            "customer.subscription.deleted",
        ):
            # Re-read rather than trust the payload: events can arrive out
            # of order, but the subscription as it is *now* can't be stale.
            await self._sync(await provider.get_subscription(data["id"]))

        elif event.type == "invoice.payment_failed":
            await self._notify_payment_failed(data.get("customer"))

        # Recorded last: if handling fails, Stripe retries and it runs
        # again — `_sync` is safe to repeat.
        await self.event_repository.create(StripeEvent(id=event.id, type=event.type))

    async def _sync(
        self,
        state: SubscriptionState,
        user_id_hint: str | None = None,
    ) -> None:
        """Copy a subscription's state into ours, and set the user's plan."""

        subscription = await self.repository.get_by_customer(state.customer_id)

        if not subscription:
            user_id = _parse_user_id(user_id_hint)

            if not user_id or not await self.user_repository.get_by_id(user_id):
                logger.warning("Stripe customer %s matches no user", state.customer_id)
                return

            subscription = Subscription(
                user_id=user_id,
                stripe_customer_id=state.customer_id,
            )
            subscription = await self.repository.create(subscription)

        # An old subscription ending must not cancel a newer active one.
        if (
            subscription.stripe_subscription_id
            and subscription.stripe_subscription_id != state.subscription_id
            and subscription.status in PRO_STATUSES
            and state.status not in PRO_STATUSES
        ):
            return

        subscription.stripe_subscription_id = state.subscription_id
        subscription.status = state.status
        subscription.interval = interval_for(state.price_id)
        subscription.current_period_end = state.current_period_end
        subscription.cancel_at_period_end = state.cancel_at_period_end

        user = await self.user_repository.get_by_id(subscription.user_id)

        was_pro = user.plan == UserPlan.PRO
        is_pro = state.status in PRO_STATUSES

        user.plan = UserPlan.PRO if is_pro else UserPlan.FREE

        # One commit for both: the subscription and the plan it grants.
        await self.repository.save(subscription)

        if is_pro and not was_pro:
            await self._send(welcome_to_pro_email(user.email))
        elif was_pro and not is_pro:
            await self._send(pro_ended_email(user.email))

    async def _notify_payment_failed(self, customer_id: str | None) -> None:

        subscription = (
            await self.repository.get_by_customer(customer_id) if customer_id else None
        )

        if not subscription:
            return

        user = await self.user_repository.get_by_id(subscription.user_id)

        await self._send(payment_failed_email(user.email))

    async def _send(self, email: Email) -> None:
        """A failed email mustn't fail the webhook — Stripe would retry the
        whole event, and the plan change already happened."""

        try:
            await self.email_sender.send(email)
        except Exception:
            logger.exception("Couldn't send billing email to %s", email.to)


def _parse_user_id(value: str | None) -> UUID | None:
    """Stripe hands back the `client_reference_id` we sent: a user id."""

    try:
        return UUID(value) if value else None
    except ValueError:
        return None
