"""Run locally on the database host: python -m backend.setup_account EMAIL."""

import argparse

from backend.api.access import issue_reset
from backend.config.config import get_settings
from backend.persistence.db import connect, initialize_database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    args = parser.parse_args()
    if not get_settings().invite_only:
        parser.error("Enable INVITE_ONLY for account setup")
    initialize_database()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute(
            "SELECT id FROM users WHERE email=? COLLATE NOCASE AND password_hash IS NULL AND google_sub IS NOT NULL",
            (args.email,),
        ).fetchall()
        if len(rows) != 1:
            parser.error("Expected exactly one existing Google account without a password")
        link = issue_reset(db, rows[0]["id"])
    print(link)


if __name__ == "__main__":
    main()
