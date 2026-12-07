"""Read-only verification script for Step 1: MariaDB connection & schema check."""

from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from music_app.config import Config
from music_app.db import check_connection, format_db_error


def main():
    print(
        f"Testing MariaDB connection to {Config.DB_USER}@{Config.DB_HOST}:{Config.DB_PORT}/{Config.DB_NAME} ..."
    )
    if not Config.SECRET_KEY:
        print("Warning: SECRET_KEY is empty in .env.")

    try:
        info = check_connection()
    except Exception as exc:
        print(f"Connection FAILED: {format_db_error(exc)}", file=sys.stderr)
        sys.exit(1)

    print(f"Connected! Database: {info['db_name']} | Server version: {info['db_version']}")

    if info["missing_tables"]:
        print(f"WARNING - Missing tables: {', '.join(info['missing_tables'])}")
    else:
        print("All 13 expected tables found.")

    print(
        f"View 'playlist_summary': {'FOUND' if info['has_playlist_summary'] else 'MISSING'}"
    )
    print(
        f"Procedure 'add_to_playlist': {'FOUND' if info['has_add_to_playlist'] else 'MISSING'}"
    )

    admin = info["admin"]
    if not admin:
        print("WARNING - No ADMIN account found in users table.")
    else:
        status_note = (
            "NEEDS PASSWORD (currently REPLACE_WITH_HASH -> run set_admin_password.py)"
            if admin["needs_password_setup"]
            else "Password hash is set."
        )
        print(
            f"Admin account: {admin['email']} (user_id={admin['user_id']}, "
            f"status={admin['status']}) -> {status_note}"
        )


if __name__ == "__main__":
    main()
