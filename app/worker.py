"""The background worker: scheduled housekeeping that no request triggers.

    arq app.worker.WorkerSettings          (the `worker` service in compose)

Like `app/api/routers.py`, this only wires things up. Each job lives in its
module's `jobs.py` and takes a database session; this file decides when it
runs. Cron jobs are `unique`, so running several workers never runs a job
twice at once.
"""

import logging
from collections.abc import Awaitable, Callable

from arq import cron
from arq.connections import RedisSettings
from arq.cron import CronJob
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import configure_logging, request_id_var
from app.db import models  # noqa: F401  — registers every table
from app.db.database import AsyncSessionLocal
from app.modules.accounts.users import jobs as user_jobs
from app.modules.owner.notifications import jobs as notification_jobs
from app.modules.owner.receipt_scans import jobs as receipt_scan_jobs
from app.shared import file_cleanup

logger = logging.getLogger(__name__)

Job = Callable[[AsyncSession], Awaitable[None]]

EVERY_5_MINUTES = set(range(0, 60, 5))


def scheduled(job: Job, **when) -> CronJob:
    """Run `job` on a cron schedule (arq's `cron()` arguments: hour,
    minute, ...), with its own session and a log ID per run."""

    async def run(ctx: dict) -> None:
        # Log lines from the run share one ID, like a request's do.
        request_id_var.set(f"job-{ctx['job_id']}")

        async with AsyncSessionLocal() as db:
            await job(db)

    return cron(run, name=job.__name__, unique=True, **when)


async def startup(ctx: dict) -> None:
    configure_logging()
    logger.info("Worker started")


class WorkerSettings:
    redis_settings = RedisSettings.from_dsn(
        settings.redis_url or "redis://localhost:6379/0"
    )

    on_startup = startup

    cron_jobs = [
        scheduled(file_cleanup.purge_deleted_files, minute=EVERY_5_MINUTES),
        # Hourly: each run emails the users for whom it's 8am locally.
        scheduled(notification_jobs.send_due_emails, minute={0}),
        scheduled(user_jobs.purge_expired_tokens, hour={3}, minute={0}),
        scheduled(
            receipt_scan_jobs.release_unused_scan_files,
            hour={3},
            minute={15},
        ),
    ]
