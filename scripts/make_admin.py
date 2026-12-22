"""Grant (or take away) admin rights. There is deliberately no API for this.

Admins look after shared reference data: the make/model catalog and the
garage directory. The user must already have an account.

Usage:
    docker compose exec api python -m scripts.make_admin someone@example.com
    docker compose exec api python -m scripts.make_admin someone@example.com --revoke
"""

import argparse
import asyncio

from app.db import models  # noqa: F401  — registers every table
from app.db.database import AsyncSessionLocal
from app.modules.accounts.users.repository import UserRepository


async def set_admin(email: str, is_admin: bool) -> None:
    async with AsyncSessionLocal() as db:
        repository = UserRepository(db)

        user = await repository.get_by_email(email.lower())

        if not user:
            raise SystemExit(f"No account for {email}. Register it first.")

        user.is_admin = is_admin
        await repository.save(user)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("email")
    parser.add_argument(
        "--revoke",
        action="store_true",
        help="take admin rights away instead",
    )
    args = parser.parse_args()

    asyncio.run(set_admin(args.email, is_admin=not args.revoke))

    print(f"{args.email} is {'no longer' if args.revoke else 'now'} an admin.")


if __name__ == "__main__":
    main()
