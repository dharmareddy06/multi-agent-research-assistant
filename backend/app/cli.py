"""Account administration. Accounts are invite only: nobody can sign up through the app.

    uv run python -m app.cli create-user you@example.com [--adopt-local-data]
    uv run python -m app.cli set-password you@example.com
    uv run python -m app.cli sign-out-everywhere you@example.com
    uv run python -m app.cli list-users

Passwords are typed at a hidden prompt, never passed on the command line.
"""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.loop import new_event_loop
from app.core.security import MIN_PASSWORD, hash_password, normalize_email
from app.database.models import (
    DEFAULT_USER_ID,
    Document,
    ResearchProject,
    User,
    UserSession,
)
from app.database.session import make_engine


def ask_password() -> str:
    while True:
        first = getpass.getpass("Password: ")
        if len(first) < MIN_PASSWORD:
            print(f"Use at least {MIN_PASSWORD} characters.")
            continue
        if getpass.getpass("Repeat it: ") == first:
            return first
        print("The passwords differ. Try again.")


async def run(args: argparse.Namespace) -> int:
    engine = make_engine(get_settings().database_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with sessions() as session:
            if args.command == "list-users":
                for user in await session.scalars(
                    select(User).where(User.id != DEFAULT_USER_ID).order_by(User.email)
                ):
                    print(user.email)
                return 0
            email = normalize_email(args.email)
            if "@" not in email:
                print("That is not an email address.")
                return 1
            user = await session.scalar(select(User).where(User.email == email))
            if args.command == "create-user":
                if user is not None:
                    print("That account exists. Use set-password to change its password.")
                    return 1
                user = User(email=email, password_hash=hash_password(ask_password()))
                session.add(user)
                await session.flush()
                if args.adopt_local_data:
                    # Research made before login existed belongs to the placeholder user.
                    for model in (ResearchProject, Document):
                        await session.execute(
                            update(model)
                            .where(model.user_id == DEFAULT_USER_ID)
                            .values(user_id=user.id)
                        )
                try:
                    await session.commit()
                except IntegrityError:
                    print("Could not create the account. Does it already exist?")
                    return 1
                print(f"Created {email}.")
                return 0
            if user is None:
                print("No account has that email.")
                return 1
            if args.command == "set-password":
                user.password_hash = hash_password(ask_password())
            await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
            await session.commit()
            print("Done. Every session of this account was signed out.")
            return 0
    finally:
        await engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-user", help="create an account")
    create.add_argument("email")
    create.add_argument(
        "--adopt-local-data",
        action="store_true",
        help="give this account the questions and documents created before login existed",
    )
    for name in ("set-password", "sign-out-everywhere"):
        commands.add_parser(name).add_argument("email")
    commands.add_parser("list-users")
    args = parser.parse_args()
    return asyncio.run(run(args), loop_factory=new_event_loop)


if __name__ == "__main__":
    sys.exit(main())
