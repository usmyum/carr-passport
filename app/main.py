from fastapi import FastAPI

from app.api.routers import business_router, common_router, owner_router, public_router
from app.core.config import settings
from app.core.logging import configure_logging, register_request_logging
from app.shared.handlers import register_exception_handlers

API_PREFIX = "/api/v1"


app = FastAPI(
    title="Car Passport API",
    description=(
        "One place for a vehicle's whole life: services, repairs, receipts, "
        "mileage and documents, whichever garage did the work."
    ),
    version="0.1.0",
)


configure_logging()

register_exception_handlers(app)
register_request_logging(app)


for router in (
    common_router,
    owner_router,
    public_router,
    business_router,
):
    app.include_router(
        router,
        prefix=API_PREFIX,
    )


@app.get(
    "/health",
    tags=["System"],
    summary="Liveness probe",
)
async def health():
    return {
        "status": "ok",
        "environment": settings.app_env,
    }
