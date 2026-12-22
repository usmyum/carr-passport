"""The text of the due-items email. Plain text, like the account emails."""

from app.core.config import settings
from app.modules.accounts.users.models import User
from app.modules.owner.dashboard.schemas import DueItem
from app.shared.due import DueStatus
from app.shared.email import Email
from app.shared.i18n import format_distance


def _when(item: DueItem, unit: str) -> str:
    parts = []

    if item.due_on:
        parts.append(item.due_on.isoformat())

    if item.due_mileage is not None:
        parts.append(f"at {format_distance(item.due_mileage, unit)}")

    return " or ".join(parts)


def _line(item: DueItem, unit: str) -> str:
    when = _when(item, unit)

    return f"- {item.title}: {item.vehicle_name}" + (f" ({when})" if when else "")


def due_email(user: User, items: list[DueItem]) -> Email:
    overdue = [item for item in items if item.status == DueStatus.OVERDUE]
    due_soon = [item for item in items if item.status == DueStatus.DUE_SOON]

    if len(items) == 1:
        label = "Overdue" if overdue else "Coming up"
        subject = f"{label}: {items[0].title} ({items[0].vehicle_name})"
    else:
        subject = f"{len(items)} things need attention on your cars"

    sections = []

    if overdue:
        sections.append(
            "Overdue:\n" + "\n".join(_line(i, user.distance_unit) for i in overdue)
        )

    if due_soon:
        sections.append(
            "Coming up:\n" + "\n".join(_line(i, user.distance_unit) for i in due_soon)
        )

    body = (
        "\n\n".join(sections)
        + f"\n\nSee everything that's due: {settings.frontend_url}/dashboard\n\n"
        "--\nYou get these because reminder emails are on. To turn them off, "
        f"go to {settings.frontend_url}/settings."
    )

    return Email(to=user.email, subject=subject, body=body)
