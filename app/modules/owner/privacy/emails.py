"""The text of this module's emails. Plain text, like the others."""

from app.shared.email import Email


def account_deleted_email(to: str) -> Email:
    return Email(
        to=to,
        subject="Your Car Passport account has been deleted",
        body=(
            "Your Car Passport account and the data that was only yours "
            "(documents, reminders, scans, share links) have been deleted, "
            "along with any vehicle only you had owned.\n\n"
            "Service records you added to cars that have since changed hands "
            "stay with those cars as part of their history, no longer linked "
            "to you.\n\n"
            "If you didn't do this, reply to this email straight away."
        ),
    )
