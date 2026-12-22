"""Shared test fixtures.

Every test runs against `TEST_DATABASE_URL` with the schema rebuilt from
`Base.metadata`, so tests never see dev data and never depend on each other.

The test database must exist. Docker Compose creates it on a fresh volume; on
an existing one, create it by hand:

    docker compose exec postgres \\
        psql -U car_passport -d car_passport \\
        -c "CREATE DATABASE car_passport_test OWNER car_passport;"
"""

import json
import re
from collections.abc import AsyncGenerator, Generator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings
from app.db import models  # noqa: F401  — registers every table on Base
from app.db.base import Base
from app.db.database import get_db
from app.main import app
from app.modules.accounts.users.repository import UserRepository
from app.shared.ai import (
    AiCallUsage,
    AiResult,
    DocumentExtraction,
    DocumentReader,
    HistorySummarizer,
    ReceiptExtraction,
    ReceiptLineItem,
    ReceiptReader,
    get_document_reader,
    get_history_summarizer,
    get_receipt_reader,
)
from app.shared.email import Email, EmailSender, get_email_sender
from app.shared.exceptions import BadRequestException
from app.shared.payments import (
    PaymentProvider,
    SubscriptionState,
    WebhookEvent,
    get_payment_provider,
)
from app.shared.rate_limit import MemoryRateLimitStore, get_rate_limit_store
from app.shared.storage import S3Storage, get_storage

# Hundreds of passwords are hashed per run; at production cost (12 rounds)
# that's most of the suite's time, and it swings with how busy the machine
# is. Hashes made at 4 rounds still verify the same way.
settings.bcrypt_rounds = 4

TEST_DATABASE_URL = (
        settings.test_database_url
        or settings.database_url + "_test"
)


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def storage() -> Generator[S3Storage]:
    """A bucket of the tests' own, emptied afterwards. The test database is
    wiped between tests, so files left in the dev bucket would be orphans."""

    storage = S3Storage(
        bucket=f"{settings.s3_bucket}-test",
        endpoint_url=settings.s3_endpoint_url,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key,
        region=settings.s3_region,
    )
    storage.ensure_bucket()

    yield storage

    pages = storage.client.get_paginator("list_objects_v2").paginate(
        Bucket=storage.bucket,
    )
    for page in pages:
        for obj in page.get("Contents", []):
            storage.client.delete_object(Bucket=storage.bucket, Key=obj["Key"])


@pytest.fixture
async def engine() -> AsyncGenerator:
    engine = create_async_engine(
        TEST_DATABASE_URL,
        echo=False,
        poolclass=None,
    )

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    yield engine

    await engine.dispose()


@pytest.fixture
async def db(engine) -> AsyncGenerator[AsyncSession]:
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with session_factory() as session:
        yield session


class Outbox(EmailSender):
    """Stands in for SMTP: keeps every email so tests can read the links."""

    def __init__(self):
        self.sent: list[Email] = []

    async def send(self, email: Email) -> None:
        self.sent.append(email)

    def latest_token(self, to: str) -> str:
        """The `?token=` from the newest email sent to `to`."""

        email = next(e for e in reversed(self.sent) if e.to == to)

        return re.search(r"token=([\w-]+)", email.body).group(1)


@pytest.fixture
def outbox() -> Outbox:
    return Outbox()


class FakeReceiptReader(ReceiptReader):
    """Stands in for Claude: returns `result` and remembers each call."""

    model_name = "fake-reader"

    def __init__(self):
        self.calls: list[str] = []
        self.result = ReceiptExtraction(
            is_vehicle_receipt=True,
            service_date="2026-03-14",
            odometer_km=48_250,
            garage_name="JOE'S AUTO SHOP",
            service_type="Oil change",
            summary="Oil and filter change",
            total=89.5,
            currency="GBP",
            line_items=[
                ReceiptLineItem(description="5W-30 oil, 4.5L", amount=52.0),
                ReceiptLineItem(description="Oil filter", amount=12.5),
                ReceiptLineItem(description="Labour", amount=25.0),
            ],
            warnings=[],
        )

    async def read(self, content: bytes, content_type: str) -> AiResult[ReceiptExtraction]:
        self.calls.append(content_type)

        return AiResult(
            output=self.result,
            usage=AiCallUsage(
                model=self.model_name,
                input_tokens=1_500,
                output_tokens=300,
            ),
        )


@pytest.fixture
def receipt_reader() -> FakeReceiptReader:
    return FakeReceiptReader()


class FakeDocumentReader(DocumentReader):
    """Stands in for Claude reading a vehicle document."""

    model_name = "fake-reader"

    def __init__(self):
        self.calls: list[str] = []
        self.result = DocumentExtraction(
            is_vehicle_document=True,
            kind="insurance",
            title="Aviva car insurance",
            issued_on="2026-06-01",
            expires_on="2027-05-31",
            registration_number=None,
            warnings=[],
        )

    async def read(self, content: bytes, content_type: str) -> AiResult[DocumentExtraction]:
        self.calls.append(content_type)

        return AiResult(
            output=self.result,
            usage=AiCallUsage(model=self.model_name, input_tokens=1_200, output_tokens=150),
        )


@pytest.fixture
def document_reader() -> FakeDocumentReader:
    return FakeDocumentReader()


class FakeHistorySummarizer(HistorySummarizer):
    """Stands in for Claude; remembers what it was told."""

    model_name = "fake-writer"

    def __init__(self):
        self.calls: list[tuple[dict, str]] = []

    async def summarize(self, facts: dict, language: str) -> AiResult[str]:
        self.calls.append((facts, language))

        return AiResult(
            output=f"A summary of {facts['checks']['record_count']} records.",
            usage=AiCallUsage(model=self.model_name, input_tokens=900, output_tokens=120),
        )


@pytest.fixture
def history_summarizer() -> FakeHistorySummarizer:
    return FakeHistorySummarizer()


class FakePaymentProvider(PaymentProvider):
    """Stands in for Stripe. Tests put subscriptions in `subscriptions`
    and post webhook events signed with `FakePaymentProvider.SIGNATURE`."""

    SIGNATURE = "valid-signature"

    def __init__(self):
        self.customers: list[str] = []
        self.checkouts: list[dict] = []
        self.subscriptions: dict[str, SubscriptionState] = {}

    async def create_customer(self, email: str, user_id: int) -> str:
        self.customers.append(email)

        return f"cus_{len(self.customers)}"

    async def create_checkout_url(self, customer_id, price_id, user_id, success_url, cancel_url):
        self.checkouts.append({"customer_id": customer_id, "price_id": price_id})

        return f"https://checkout.stripe.test/{customer_id}"

    async def create_portal_url(self, customer_id: str, return_url: str) -> str:
        return f"https://billing.stripe.test/{customer_id}"

    async def get_subscription(self, subscription_id: str) -> SubscriptionState:
        return self.subscriptions[subscription_id]

    def parse_webhook(self, payload: bytes, signature: str | None) -> WebhookEvent:
        if signature != self.SIGNATURE:
            raise BadRequestException("Invalid webhook signature")

        event = json.loads(payload)

        return WebhookEvent(event["id"], event["type"], event["data"]["object"])


@pytest.fixture
def payment_provider() -> FakePaymentProvider:
    return FakePaymentProvider()


@pytest.fixture
async def client(
        db: AsyncSession,
        outbox: Outbox,
        receipt_reader: FakeReceiptReader,
        document_reader: FakeDocumentReader,
        history_summarizer: FakeHistorySummarizer,
        payment_provider: FakePaymentProvider,
        storage: S3Storage,
) -> AsyncGenerator[AsyncClient]:
    """An HTTP client wired to the app, sharing the test's session."""

    async def override_get_db() -> AsyncGenerator[AsyncSession]:
        yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_email_sender] = lambda: outbox
    app.dependency_overrides[get_receipt_reader] = lambda: receipt_reader
    app.dependency_overrides[get_document_reader] = lambda: document_reader
    app.dependency_overrides[get_history_summarizer] = lambda: history_summarizer
    app.dependency_overrides[get_payment_provider] = lambda: payment_provider
    app.dependency_overrides[get_storage] = lambda: storage

    # Fresh counters per test (all requests share one IP), and never the
    # real Redis: tests mustn't share state through it.
    rate_limits = MemoryRateLimitStore()
    app.dependency_overrides[get_rate_limit_store] = lambda: rate_limits

    async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
    ) as http_client:
        yield http_client

    app.dependency_overrides.clear()


@pytest.fixture
async def admin_headers(
        client: AsyncClient,
        outbox: Outbox,
        db: AsyncSession,
) -> dict:
    """Auth headers for a verified admin, who can edit the catalog."""

    tokens = await register_verified(client, outbox, "admin@example.com")

    repository = UserRepository(db)
    admin = await repository.get_by_email("admin@example.com")
    admin.is_admin = True
    await repository.save(admin)

    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest.fixture
async def make(client: AsyncClient, admin_headers: dict) -> dict:
    """A persisted make, for tests that need something to hang a model off."""

    response = await client.post(
        "/api/v1/makes",
        json={"name": "Toyota"},
        headers=admin_headers,
    )

    return response.json()


@pytest.fixture
async def vehicle_model(
        client: AsyncClient,
        make: dict,
        admin_headers: dict,
) -> dict:
    response = await client.post(
        f"/api/v1/models/make/{make['id']}",
        json={"name": "Corolla"},
        headers=admin_headers,
    )

    return response.json()


@pytest.fixture
async def garage(client: AsyncClient, admin_headers: dict) -> dict:
    response = await client.post(
        "/api/v1/garages",
        json={"name": "Joe's Auto Shop"},
        headers=admin_headers,
    )

    return response.json()


async def register_verified(
        client: AsyncClient,
        outbox: Outbox,
        email: str,
) -> dict:
    """Sign up and click the verification link, like a real user would."""

    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "supersecret",
        },
    )

    verified = await client.post(
        "/api/v1/auth/verify-email",
        json={"token": outbox.latest_token(email)},
    )
    assert verified.status_code == 200

    return response.json()


@pytest.fixture
async def user(client: AsyncClient, outbox: Outbox) -> dict:
    """A registered, verified user with tokens, for tests that need auth."""

    return await register_verified(client, outbox, "owner@example.com")


@pytest.fixture
def auth_headers(user: dict) -> dict:
    return {"Authorization": f"Bearer {user['access_token']}"}


@pytest.fixture
async def other_headers(client: AsyncClient, outbox: Outbox) -> dict:
    """Auth headers for a second verified user — a buyer, or a stranger."""

    tokens = await register_verified(client, outbox, "other@example.com")

    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest.fixture
async def vehicle(
        client: AsyncClient,
        vehicle_model: dict,
        auth_headers: dict,
) -> dict:
    """A vehicle owned by the `user` fixture."""

    response = await client.post(
        "/api/v1/vehicles",
        json={
            "model_id": vehicle_model["id"],
            "year": 2019,
            "vin": "JTDBR32E720012345",
        },
        headers=auth_headers,
    )

    return response.json()


@pytest.fixture
async def service_record(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
) -> dict:
    response = await client.post(
        f"/api/v1/service-records/vehicle/{vehicle['id']}",
        json={
            "service_date": "2026-01-15",
            "description": "Oil change",
        },
        headers=auth_headers,
    )

    return response.json()


@pytest.fixture
def sell_vehicle(
        client: AsyncClient,
        vehicle: dict,
        auth_headers: dict,
        other_headers: dict,
):
    """Call to sell `vehicle` from the `user` fixture to `other_headers`'s user."""

    async def sell() -> None:
        offer = await client.post(
            f"/api/v1/transfers/vehicle/{vehicle['id']}",
            json={"to_email": "other@example.com"},
            headers=auth_headers,
        )
        accepted = await client.post(
            f"/api/v1/transfers/{offer.json()['id']}/accept",
            headers=other_headers,
        )
        assert accepted.status_code == 200

    return sell
