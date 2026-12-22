"""Deleting stored files after the rows that point at them are gone.

A file's row can disappear many ways: deleted directly, or cascaded from a
vehicle or a user. The app doesn't see cascades, so Postgres does the
bookkeeping: a trigger on every table that holds a file key copies the key
into `deleted_files` as the row goes, in the same transaction. If the
delete rolls back, so does the queue entry.

The worker then empties the queue (`delete_queued_files`), deleting each
file from storage — unless another row still uses the same key (a scanned
receipt's file is shared by the scan and the receipt it became).

To give a new table this behaviour, call `delete_file_with_row()` under its
model and repeat the trigger in that table's migration.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import (
    DDL,
    DateTime,
    Integer,
    String,
    Table,
    event,
    exists,
    func,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, utc_now
from app.shared.exceptions import StorageException
from app.shared.storage import Storage, get_storage

logger = logging.getLogger(__name__)

# Files deleted per run. A run is quick; the next one picks up the rest.
BATCH_SIZE = 100

# After this many failed attempts a file is left for a human (and logged
# as an error on every run until then).
MAX_ATTEMPTS = 10


class DeletedFile(Base):
    """A stored file whose row is gone, waiting to be deleted."""

    __tablename__ = "deleted_files"

    # The storage key itself: queuing the same file twice is a no-op.
    file_key: Mapped[str] = mapped_column(
        String(500),
        primary_key=True,
    )

    queued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )

    attempts: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    last_error: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
    )


# The trigger function, shared by every watched table. The column to read
# is the trigger's argument, so one function serves them all.
QUEUE_FUNCTION = """
CREATE OR REPLACE FUNCTION queue_file_deletion() RETURNS trigger AS $$
DECLARE
    key text := to_jsonb(OLD) ->> TG_ARGV[0];
BEGIN
    IF key IS NOT NULL THEN
        INSERT INTO deleted_files (file_key) VALUES (key)
        ON CONFLICT (file_key) DO NOTHING;
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
"""


def trigger_sql(table: str, column: str) -> str:
    return (
        f"CREATE TRIGGER {table}_queue_file_deletion "
        f"AFTER DELETE ON {table} FOR EACH ROW "
        f"EXECUTE FUNCTION queue_file_deletion('{column}')"
    )


@dataclass(frozen=True)
class FileColumn:
    table: Table
    column: str


# Every (table, column) holding a file key. Filled in as models are
# imported; `app/db/models.py` imports them all.
FILE_COLUMNS: list[FileColumn] = []


def delete_file_with_row(table: Table, column: str = "file_key") -> None:
    """Queue `column`'s file for deletion whenever a row of `table` goes.

    Registers the trigger for `Base.metadata.create_all()` (tests); the
    migration that adds the table must create the same trigger.
    """

    FILE_COLUMNS.append(FileColumn(table, column))

    event.listen(
        table,
        "after_create",
        DDL(QUEUE_FUNCTION).execute_if(dialect="postgresql"),
    )
    event.listen(
        table,
        "after_create",
        DDL(trigger_sql(table.name, column)).execute_if(dialect="postgresql"),
    )


async def purge_deleted_files(db: AsyncSession) -> None:
    """The background job (scheduled in `app/worker.py`)."""

    deleted = await delete_queued_files(db, get_storage())

    if deleted:
        logger.info("Deleted %d stored files", deleted)


async def delete_queued_files(db: AsyncSession, storage: Storage) -> int:
    """Delete one batch of queued files. Returns how many were deleted.

    Safe to run twice at once: rows being handled are locked, and another
    run skips them.
    """

    queued = (
        await db.scalars(
            select(DeletedFile)
            .where(DeletedFile.attempts < MAX_ATTEMPTS)
            .order_by(DeletedFile.queued_at)
            .limit(BATCH_SIZE)
            .with_for_update(skip_locked=True)
        )
    ).all()

    deleted = 0

    for entry in queued:

        if await _still_used(db, entry.file_key):
            # Another row adopted the file; it's that row's to delete.
            await db.delete(entry)
            continue

        try:
            await storage.delete(entry.file_key)
        except StorageException as exc:
            entry.attempts += 1
            entry.last_error = str(exc.__cause__ or exc)[:500]
            logger.warning(
                "Could not delete %s (attempt %d)",
                entry.file_key,
                entry.attempts,
            )
            continue

        await db.delete(entry)
        deleted += 1

    await db.commit()

    await _report_stuck(db)

    return deleted


async def queue_files(db: AsyncSession, keys: list[str]) -> None:
    """Queue files whose rows stay (e.g. an expired scan keeps its row).
    The caller commits, together with clearing the rows' keys."""

    for key in keys:
        await db.merge(DeletedFile(file_key=key))


async def _still_used(db: AsyncSession, key: str) -> bool:

    return bool(
        await db.scalar(
            select(
                or_(
                    *(
                        exists().where(f.table.c[f.column] == key)
                        for f in FILE_COLUMNS
                    )
                )
            )
        )
    )


async def _report_stuck(db: AsyncSession) -> None:

    stuck = await db.scalar(
        select(func.count())
        .select_from(DeletedFile)
        .where(DeletedFile.attempts >= MAX_ATTEMPTS)
    )

    if stuck:
        logger.error(
            "%d files could not be deleted after %d attempts; "
            "see the deleted_files table",
            stuck,
            MAX_ATTEMPTS,
        )

