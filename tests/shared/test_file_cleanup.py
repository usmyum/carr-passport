"""Stored files are deleted after their rows, however the rows go."""

from datetime import timedelta

from botocore.exceptions import ClientError
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utc_now
from app.modules.history.receipts.models import Receipt
from app.modules.owner.documents.models import VehicleDocument
from app.modules.owner.receipt_scans.jobs import release_unused_scan_files
from app.modules.owner.receipt_scans.models import ReceiptScan
from app.shared.exceptions import StorageException
from app.shared.file_cleanup import MAX_ATTEMPTS, DeletedFile, delete_queued_files
from app.shared.storage import S3Storage

PDF = ("receipt.pdf", b"%PDF-1.4 receipt", "application/pdf")
PHOTO = ("receipt.jpg", b"\xff\xd8\xff fake jpeg", "image/jpeg")


def is_stored(storage: S3Storage, key: str) -> bool:
    try:
        storage.client.head_object(Bucket=storage.bucket, Key=key)
    except ClientError:
        return False

    return True


async def queued_keys(db: AsyncSession) -> set[str]:
    return set(await db.scalars(select(DeletedFile.file_key)))


async def upload_receipt(client, service_record, headers) -> str:
    response = await client.post(
        f"/api/v1/receipts/service-record/{service_record['id']}",
        files={"file": PDF},
        headers=headers,
    )

    return response.json()["id"]


async def file_key(db: AsyncSession, model, row_id) -> str:
    return await db.scalar(select(model.file_key).where(model.id == row_id))


async def test_deleting_a_receipt_deletes_its_file(
        client: AsyncClient,
        db: AsyncSession,
        storage: S3Storage,
        service_record: dict,
        auth_headers: dict,
):
    receipt_id = await upload_receipt(client, service_record, auth_headers)
    key = await file_key(db, Receipt, receipt_id)

    await client.delete(f"/api/v1/receipts/{receipt_id}", headers=auth_headers)

    # Queued with the delete; the file waits for the worker.
    assert await queued_keys(db) == {key}
    assert is_stored(storage, key)

    assert await delete_queued_files(db, storage) == 1

    assert not is_stored(storage, key)
    assert await queued_keys(db) == set()


async def test_deleting_a_vehicle_deletes_every_file_under_it(
        client: AsyncClient,
        db: AsyncSession,
        storage: S3Storage,
        vehicle: dict,
        service_record: dict,
        auth_headers: dict,
):
    """The rows go by database cascade, which the app never sees."""

    receipt_id = await upload_receipt(client, service_record, auth_headers)
    document = await client.post(
        f"/api/v1/documents/vehicle/{vehicle['id']}",
        data={"kind": "insurance"},
        files={"file": PDF},
        headers=auth_headers,
    )
    scan = await client.post(
        f"/api/v1/receipt-scans/vehicle/{vehicle['id']}",
        files={"file": PHOTO},
        headers=auth_headers,
    )

    keys = {
        await file_key(db, Receipt, receipt_id),
        await file_key(db, VehicleDocument, document.json()["id"]),
        await file_key(db, ReceiptScan, scan.json()["id"]),
    }

    deleted = await client.delete(
        f"/api/v1/vehicles/{vehicle['id']}",
        headers=auth_headers,
    )
    assert deleted.status_code == 204

    assert await queued_keys(db) == keys

    await delete_queued_files(db, storage)

    assert not any(is_stored(storage, key) for key in keys)


async def test_a_saved_scan_hands_its_file_to_the_receipt(
        client: AsyncClient,
        db: AsyncSession,
        storage: S3Storage,
        vehicle: dict,
        auth_headers: dict,
):
    scanned = (
        await client.post(
            f"/api/v1/receipt-scans/vehicle/{vehicle['id']}",
            files={"file": PHOTO},
            headers=auth_headers,
        )
    ).json()
    key = await file_key(db, ReceiptScan, scanned["id"])

    record = await client.post(
        f"/api/v1/receipt-scans/{scanned['id']}/service-record",
        json=scanned["draft"],
        headers=auth_headers,
    )
    receipt = await db.scalar(
        select(Receipt).where(Receipt.service_record_id == record.json()["id"])
    )

    assert receipt.file_key == key
    assert await file_key(db, ReceiptScan, scanned["id"]) is None

    # So deleting the receipt really deletes the photo.
    await client.delete(f"/api/v1/receipts/{receipt.id}", headers=auth_headers)
    await delete_queued_files(db, storage)

    assert not is_stored(storage, key)


async def test_a_file_still_in_use_is_not_deleted(
        client: AsyncClient,
        db: AsyncSession,
        storage: S3Storage,
        service_record: dict,
        auth_headers: dict,
):
    """Belt and braces: if another row still points at a queued key, the
    file stays and the queue entry is dropped."""

    receipt_id = await upload_receipt(client, service_record, auth_headers)
    key = await file_key(db, Receipt, receipt_id)

    db.add(DeletedFile(file_key=key))
    await db.commit()

    assert await delete_queued_files(db, storage) == 0
    assert is_stored(storage, key)
    assert await queued_keys(db) == set()


class BrokenStorage(S3Storage):
    def __init__(self):
        pass

    async def delete(self, key: str) -> None:
        raise StorageException("Could not delete the file")


async def test_failed_deletes_are_retried_then_reported(
        db: AsyncSession,
        caplog,
):
    db.add(DeletedFile(file_key="receipts/stuck.pdf"))
    await db.commit()

    for _ in range(MAX_ATTEMPTS + 1):
        await delete_queued_files(db, BrokenStorage())

    entry = await db.get(DeletedFile, "receipts/stuck.pdf")
    await db.refresh(entry)

    # Stops at the limit and stays queued for a human to look at.
    assert entry.attempts == MAX_ATTEMPTS
    assert "could not be deleted" in caplog.text


async def test_unsaved_scans_lose_their_file_after_30_days(
        client: AsyncClient,
        db: AsyncSession,
        vehicle: dict,
        auth_headers: dict,
):
    old, recent = [
        (
            await client.post(
                f"/api/v1/receipt-scans/vehicle/{vehicle['id']}",
                files={"file": PHOTO},
                headers=auth_headers,
            )
        ).json()
        for _ in range(2)
    ]
    old_key = await file_key(db, ReceiptScan, old["id"])

    await db.execute(
        update(ReceiptScan)
        .where(ReceiptScan.id == old["id"])
        .values(created_at=utc_now() - timedelta(days=31))
    )
    await db.commit()

    await release_unused_scan_files(db)

    db.expire_all()
    assert await file_key(db, ReceiptScan, old["id"]) is None
    assert await file_key(db, ReceiptScan, recent["id"]) is not None
    assert await queued_keys(db) == {old_key}

    # The row stays (it's the usage log); saving it now asks for a rescan.
    saved = await client.post(
        f"/api/v1/receipt-scans/{old['id']}/service-record",
        json=old["draft"],
        headers=auth_headers,
    )

    assert saved.status_code == 409
    assert "Scan the receipt again" in saved.json()["error"]["message"]
