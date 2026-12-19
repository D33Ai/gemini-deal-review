"""Trusted local CLI for the shared synthetic entitlement-store prototype."""
from argparse import ArgumentParser
from pathlib import Path
import sqlite3
import sys

from .access import AccessStore, EntitlementUnavailable, GRANTS, initialize_database


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="Create a new DB; refuse an existing path")
    init.add_argument("database", type=Path)
    revoke = commands.add_parser("revoke", help="Remove a synthetic principal's grant")
    revoke.add_argument("database", type=Path)
    revoke.add_argument("principal", choices=GRANTS)
    revoke.add_argument("deal_id")
    args = parser.parse_args()
    try:
        if args.command == "init":
            initialize_database(args.database)
            print("Synthetic entitlement database initialized.")
        else:
            store = AccessStore(args.database)
            try:
                store.revoke(args.principal, args.deal_id)
            finally:
                store.close()
            print("Revocation committed (idempotent).")
    except FileExistsError:
        print("Refusing to overwrite an existing entitlement database.", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, EntitlementUnavailable, ValueError):
        print("Entitlement operation failed; verify the local database.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
