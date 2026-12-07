"""CLI script to set or update the seeded ADMIN password using Werkzeug."""

import argparse
import getpass
from pathlib import Path
import sys
from werkzeug.security import generate_password_hash

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from music_app.db import format_db_error, query_one, transaction


MIN_PASSWORD_LENGTH = 8


def main():
    parser = argparse.ArgumentParser(
        description="Set the password hash for the seeded ADMIN account in music_app."
    )
    parser.add_argument(
        "--password",
        help="Admin password (if omitted, you will be prompted securely).",
    )
    args = parser.parse_args()

    password = args.password
    if password is None:
        password = getpass.getpass("Enter new admin password (min 8 chars): ")
        confirm = getpass.getpass("Confirm new admin password: ")
        if password != confirm:
            print("Error: Passwords do not match.", file=sys.stderr)
            sys.exit(1)

    if len(password) < MIN_PASSWORD_LENGTH:
        print(
            f"Error: Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
            file=sys.stderr,
        )
        sys.exit(1)

    try:
        admin = query_one(
            "SELECT user_id, name, email FROM users WHERE role = 'ADMIN'"
        )
        if not admin:
            print(
                "Error: No ADMIN user found in the users table.",
                file=sys.stderr,
            )
            sys.exit(1)

        password_hash = generate_password_hash(password)
        with transaction() as (_, cursor):
            cursor.execute(
                "UPDATE users SET password_hash = %s WHERE user_id = %s AND role = 'ADMIN'",
                (password_hash, admin["user_id"]),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("Failed to update admin password.")

        print(
            f"Success: Password updated for ADMIN '{admin['email']}' "
            f"(user_id={admin['user_id']})."
        )
    except Exception as exc:
        print(f"Error: {format_db_error(exc)}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
