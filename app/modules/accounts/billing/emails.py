"""Billing emails. Plain text, like the account emails in `users`."""

from app.core.config import settings
from app.shared.email import Email

_MANAGE = f"Manage your subscription: {settings.frontend_url}/billing"


def welcome_to_pro_email(to: str) -> Email:
    return Email(
        to=to,
        subject="Welcome to Car Passport Pro",
        body=(
            "Thanks for upgrading! Your account is now on Pro: unlimited "
            "receipt scans, and every AI feature as it arrives.\n\n"
            f"{_MANAGE}"
        ),
    )


def payment_failed_email(to: str) -> Email:
    return Email(
        to=to,
        subject="Your Car Passport payment didn't go through",
        body=(
            "We couldn't take your latest payment for Car Passport Pro. "
            "Stripe will try again over the next few days, and you keep Pro "
            "in the meantime.\n\n"
            "To avoid losing it, please update your card:\n\n"
            f"{_MANAGE}"
        ),
    )


def pro_ended_email(to: str) -> Email:
    return Email(
        to=to,
        subject="Your Car Passport Pro plan has ended",
        body=(
            "Your account is back on the free plan. Your vehicles, records "
            "and receipts are all still there; AI features are limited to "
            f"{settings.free_ai_actions_per_month} uses a month again.\n\n"
            f"You can resubscribe any time: {settings.frontend_url}/billing"
        ),
    )
