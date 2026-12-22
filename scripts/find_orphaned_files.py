"""Find stored files no row points at, e.g. from before files were deleted
with their rows. Reports only, unless --queue is given.

    docker compose exec api python -m scripts.find_orphaned_files
    docker compose exec api python -m scripts.find_orphaned_files --queue

--queue hands the orphans to the worker's deletion queue, which checks
each one is still unused right before deleting it. Files younger than a
day are skipped: their row may not be committed yet.
"""

import argparse
import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db import models  # noqa: F401  — registers every table (and FILE_COLUMNS)
from app.db.database import AsyncSessionLocal
from app.shared.file_cleanup import FILE_COLUMNS, DeletedFile, queue_files
from app.shared.storage import get_storage

MIN_AGE = timedelta(days=1)


def stored_keys(older_than: datetime) -> set[str]:
    storage = get_storage()
    pages = storage.client.get_paginator("list_objects_v2").paginate(
        Bucket=storage.bucket,
    )

    return {
        obj["Key"]
        for page in pages
        for obj in page.get("Contents", [])
        if obj["LastModified"] < older_than
    }


async def main(queue: bool) -> None:
    stored = await asyncio.to_thread(stored_keys, datetime.now(UTC) - MIN_AGE)

    async with AsyncSessionLocal() as db:
        referenced = set()

        for file_column in FILE_COLUMNS:
            referenced |= set(
                await db.scalars(select(file_column.table.c[file_column.column]))
            )

        already_queued = set(await db.scalars(select(DeletedFile.file_key)))

        orphans = sorted(stored - referenced - already_queued)

        print(
            f"{len(stored)} files older than a day, {len(orphans)} not used "
            f"by any row, {len(already_queued)} already queued."
        )

        for key in orphans[:20]:
            print(f"  {key}")

        if len(orphans) > 20:
            print(f"  ... and {len(orphans) - 20} more")

        if queue and orphans:
            await queue_files(db, orphans)
            await db.commit()
            print(f"Queued {len(orphans)}; the worker deletes them within minutes.")
        elif orphans:
            print("Run again with --queue to delete them.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--queue", action="store_true")
    asyncio.run(main(parser.parse_args().queue))
