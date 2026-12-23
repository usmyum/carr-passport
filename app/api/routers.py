"""Which routes each audience gets.

Modules define routes; this file decides which app serves them. `main.py`
mounts these routers and nothing else, so adding an app (garages, fleets,
insurers…) means a new router here, not a longer list in `main.py`.

URLs are unchanged by this grouping: only `business_router` adds a prefix.
"""

from fastapi import APIRouter

from app.modules.accounts.ai_usage.router import router as ai_usage_router
from app.modules.accounts.billing.router import router as billing_router
from app.modules.accounts.users.router import auth_router, users_router
from app.modules.catalog.makes.router import router as makes_router
from app.modules.catalog.vehicle_models.router import router as vehicle_models_router
from app.modules.history.garages.router import router as garages_router
from app.modules.history.mileage_logs.router import router as mileage_logs_router
from app.modules.history.ownerships.router import router as ownerships_router
from app.modules.history.receipts.router import router as receipts_router
from app.modules.history.service_records.router import router as service_records_router
from app.modules.history.vehicles.router import router as vehicles_router
from app.modules.owner.dashboard.router import router as dashboard_router
from app.modules.owner.documents.router import router as documents_router
from app.modules.owner.privacy.router import router as privacy_router
from app.modules.owner.receipt_scans.router import router as receipt_scans_router
from app.modules.owner.reminders.router import router as reminders_router
from app.modules.owner.shares.router import public_router as public_history_router
from app.modules.owner.shares.router import router as shares_router


def _combine(*routers: APIRouter, prefix: str = "") -> APIRouter:
    combined = APIRouter(prefix=prefix)

    for router in routers:
        combined.include_router(router)

    return combined


# Every app: signing in, the account, its plan and AI allowance, and the
# make/model catalog.
common_router = _combine(
    auth_router,
    users_router,
    billing_router,
    ai_usage_router,
    makes_router,
    vehicle_models_router,
)

# The consumer app: an owner's cars, their history, and owner-only tools.
owner_router = _combine(
    vehicles_router,
    ownerships_router,
    garages_router,
    service_records_router,
    receipts_router,
    mileage_logs_router,
    receipt_scans_router,
    documents_router,
    reminders_router,
    dashboard_router,
    shares_router,
    privacy_router,
)

# No login: shared history links (the buyer's view).
public_router = _combine(
    public_history_router,
)

# The garage app. Empty until its modules land in `app/modules/business/`.
business_router = _combine(
    prefix="/business",
)
