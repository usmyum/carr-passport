from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.modules.accounts.billing.repository import StripeEventRepository, SubscriptionRepository
from app.modules.accounts.billing.schemas import (
    CheckoutRequest,
    RedirectResponse,
    SubscriptionResponse,
)
from app.modules.accounts.billing.service import BillingService
from app.modules.accounts.users.dependencies import CurrentUser
from app.modules.accounts.users.repository import UserRepository
from app.shared.email import EmailSender, get_email_sender
from app.shared.payments import PaymentProvider, get_payment_provider

router = APIRouter(
    prefix="/billing",
    tags=["Billing"],
)


def get_billing_service(
    db: AsyncSession = Depends(get_db),
    email_sender: EmailSender = Depends(get_email_sender),
) -> BillingService:

    return BillingService(
        repository=SubscriptionRepository(db),
        event_repository=StripeEventRepository(db),
        user_repository=UserRepository(db),
        email_sender=email_sender,
    )


@router.post(
    "/checkout",
    response_model=RedirectResponse,
    summary="Start upgrading to Pro (returns a Stripe Checkout link)",
)
async def create_checkout(
    current_user: CurrentUser,
    data: CheckoutRequest | None = None,
    provider: PaymentProvider = Depends(get_payment_provider),
    service: BillingService = Depends(get_billing_service),
):
    url = await service.create_checkout_url(
        current_user,
        (data or CheckoutRequest()).interval,
        provider,
    )

    return RedirectResponse(url=url)


@router.post(
    "/portal",
    response_model=RedirectResponse,
    summary="Manage card, plan and invoices (returns a Stripe portal link)",
)
async def create_portal(
    current_user: CurrentUser,
    provider: PaymentProvider = Depends(get_payment_provider),
    service: BillingService = Depends(get_billing_service),
):
    return RedirectResponse(url=await service.create_portal_url(current_user, provider))


@router.get(
    "/subscription",
    response_model=SubscriptionResponse,
    summary="Your plan and subscription",
)
async def get_subscription(
    current_user: CurrentUser,
    service: BillingService = Depends(get_billing_service),
):
    subscription = await service.get_subscription(current_user)

    return SubscriptionResponse(
        plan=current_user.plan,
        status=subscription.status if subscription else None,
        interval=subscription.interval if subscription else None,
        current_period_end=subscription.current_period_end if subscription else None,
        cancel_at_period_end=subscription.cancel_at_period_end if subscription else False,
    )


@router.post(
    "/webhook",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Stripe → us. Not for clients: authenticated by Stripe's signature.",
    include_in_schema=False,
)
async def stripe_webhook(
    request: Request,
    provider: PaymentProvider = Depends(get_payment_provider),
    service: BillingService = Depends(get_billing_service),
):
    # The signature covers the exact bytes Stripe sent, so read them raw —
    # parsing to JSON first would break verification.
    await service.handle_webhook(
        await request.body(),
        request.headers.get("stripe-signature"),
        provider,
    )
