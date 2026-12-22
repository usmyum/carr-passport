"""Single import point for every ORM model.

Alembic's `env.py` imports this so autogenerate can see the full metadata.
Every new module must add its models here or migrations will silently miss
the new tables.
"""

from app.modules.accounts.ai_usage.models import AiUsage
from app.modules.accounts.billing.models import StripeEvent, Subscription
from app.modules.accounts.users.models import OneTimeToken, RefreshToken, User
from app.modules.catalog.makes.models import Make
from app.modules.catalog.vehicle_models.models import VehicleModel
from app.modules.history.garages.models import Garage
from app.modules.history.mileage_logs.models import MileageLog
from app.modules.history.ownerships.models import OwnershipTransfer, VehicleOwnership
from app.modules.history.receipts.models import Receipt
from app.modules.history.service_records.models import ServiceRecord
from app.modules.history.vehicles.models import Vehicle
from app.modules.owner.documents.models import VehicleDocument
from app.modules.owner.notifications.models import DueNotification
from app.modules.owner.receipt_scans.models import ReceiptScan
from app.modules.owner.reminders.models import Reminder
from app.modules.owner.shares.models import VehicleShare
from app.shared.file_cleanup import DeletedFile

__all__ = [
    "AiUsage",
    "DeletedFile",
    "DueNotification",
    "Garage",
    "Make",
    "MileageLog",
    "OneTimeToken",
    "OwnershipTransfer",
    "Receipt",
    "ReceiptScan",
    "RefreshToken",
    "Reminder",
    "ServiceRecord",
    "StripeEvent",
    "Subscription",
    "User",
    "VehicleModel",
    "Vehicle",
    "VehicleDocument",
    "VehicleOwnership",
    "VehicleShare",
]
