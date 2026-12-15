"""Database commands. Run from the repository root:

python -m citegate.db migrate
python -m citegate.db add-key NAME [--rate 60] [--daily-usd 0.10]
python -m citegate.db revoke-key NAME
python -m citegate.db hash-password      (asks for the dashboard password; prints its hash)
python -m citegate.db seed-demo          (adds synthetic dashboard data)
"""

import argparse
import asyncio
import getpass
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

import asyncpg

from citegate.api.admin import hasher
from citegate.auth.keys import create_key, revoke_key
from citegate.config import MICRO, Settings
from citegate.db import demo, migrate


async def run(url: str, args: argparse.Namespace) -> int:
    conn = await asyncpg.connect(url)
    try:
        if args.command == "migrate":
            applied = await migrate(conn)
            print("Applied: " + ", ".join(applied) if applied else "Up to date.")
        elif args.command == "seed-demo":
            rows, tests = await demo.seed(conn, datetime.now(UTC))
            print(f"Added {rows} synthetic ledger rows and {tests} synthetic load tests.")
        elif args.command == "add-key":
            try:
                key = await create_key(conn, args.name, args.rate, int(args.daily_usd * MICRO))
            except asyncpg.UniqueViolationError:
                print(f"A key named {args.name!r} exists already.", file=sys.stderr)
                return 1
            print(f"Key for {args.name!r} (shown once; store it now):\n{key}")
        elif not await revoke_key(conn, args.name):
            print(f"No active key named {args.name!r}.", file=sys.stderr)
            return 1
        else:
            print(f"Revoked {args.name!r}.")
    finally:
        await conn.close()
    return 0


def usd(text: str) -> Decimal:
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("not a number") from None
    if not value.is_finite() or value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m citegate.db")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("migrate", help="apply new SQL migrations")
    add = sub.add_parser("add-key", help="create an API key (shown once)")
    add.add_argument("name")
    add.add_argument("--rate", type=int, default=60, help="requests per minute")
    add.add_argument(
        "--daily-usd", type=usd, default=Decimal("0.10"), help="daily hosted limit in USD"
    )
    revoke = sub.add_parser("revoke-key", help="revoke an API key")
    revoke.add_argument("name")
    sub.add_parser("hash-password", help="print the argon2 hash of a dashboard password")
    sub.add_parser("seed-demo", help="add synthetic keys, ledger rows and load tests")
    args = parser.parse_args(argv)
    if args.command == "hash-password":
        password = getpass.getpass("Dashboard password (at least 12 characters): ")
        if len(password) < 12 or password != getpass.getpass("Again: "):
            print("Too short, or the two entries differ.", file=sys.stderr)
            return 1
        print("Put this in .env as CITEGATE_ADMIN_PASSWORD_HASH (single quotes keep the $ signs):")
        print(f"CITEGATE_ADMIN_PASSWORD_HASH='{hasher.hash(password)}'")
        return 0
    if args.command == "add-key" and args.rate <= 0:
        parser.error("--rate must be above 0")

    url = Settings().database_url
    if url is None:
        raise SystemExit("Set CITEGATE_DATABASE_URL (see .env.example).")
    return asyncio.run(run(url.get_secret_value(), args))


if __name__ == "__main__":
    sys.exit(main())
