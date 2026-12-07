"""Database connection, transaction helpers, and error translation for MariaDB."""

from contextlib import contextmanager
import ssl
import pymysql
from pymysql.cursors import DictCursor
from music_app.config import Config


class DatabaseConfigError(Exception):
    """Raised when required database configuration in .env is missing or unset."""


def get_connection():
    """Return a new PyMySQL connection using credentials from Config (.env)."""
    if not Config.DB_USER or not Config.DB_NAME:
        raise DatabaseConfigError(
            "DB_USER and DB_NAME must be configured in your .env file."
        )
    if Config.DB_PASSWORD == "REPLACE_WITH_YOUR_DB_PASSWORD":
        raise DatabaseConfigError(
            "Please replace DB_PASSWORD in .env with your MariaDB password for "
            f"user '{Config.DB_USER}'."
        )

    connect_kwargs = {
        "host": Config.DB_HOST,
        "port": Config.DB_PORT,
        "user": Config.DB_USER,
        "password": Config.DB_PASSWORD,
        "database": Config.DB_NAME,
        "charset": "utf8mb4",
        "cursorclass": DictCursor,
        "autocommit": False,
        "connect_timeout": 30,
    }
    if Config.DB_SSL:
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        connect_kwargs["ssl"] = ssl_ctx

    return pymysql.connect(**connect_kwargs)


@contextmanager
def transaction():
    """Yield (conn, cursor) inside an explicit transaction with auto commit/rollback."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        conn.begin()
        yield conn, cursor
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()
        conn.close()


def query_one(sql, params=None):
    """Execute a parameterised SELECT query and return a single row dict or None."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(sql, params or ())
        return cursor.fetchone()
    finally:
        cursor.close()
        conn.close()


def query_all(sql, params=None):
    """Execute a parameterised SELECT query and return all rows as a list of dicts."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(sql, params or ())
        return cursor.fetchall()
    finally:
        cursor.close()
        conn.close()


def execute_write(sql, params=None):
    """Execute a single parameterised INSERT/UPDATE/DELETE inside a transaction."""
    with transaction() as (_, cursor):
        affected = cursor.execute(sql, params or ())
        return {"rowcount": affected, "lastrowid": cursor.lastrowid}


def format_db_error(exc):
    """Translate PyMySQL and config exceptions into clear user-facing messages."""
    if isinstance(exc, DatabaseConfigError):
        return str(exc)

    if isinstance(exc, (pymysql.err.OperationalError, pymysql.err.InterfaceError)):
        code = exc.args[0] if exc.args else None
        if code == 1045:
            return (
                "Database authentication failed. Check DB_USER and DB_PASSWORD in .env."
            )
        if code == 1049:
            return (
                f"Database '{Config.DB_NAME}' was not found on {Config.DB_HOST}."
            )
        if code == 3159:
            return (
                "Database requires a secure SSL connection. Set DB_SSL=true in your environment variables."
            )
        code_note = f" (code {code})" if code else ""
        return (
            "Could not connect to the MariaDB/MySQL server"
            f"{code_note}. Verify DB_HOST, DB_PORT, firewall access, and DB_SSL settings."
        )

    if isinstance(exc, pymysql.err.IntegrityError):
        code = exc.args[0] if exc.args else None
        msg = str(exc.args[1]) if len(exc.args) > 1 else str(exc)
        lower_msg = msg.lower()

        if code == 1062:
            if "email" in lower_msg:
                return "An account with that email address already exists."
            if "genre_name" in lower_msg:
                return "A genre with that name already exists."
            if "playlist_name" in lower_msg:
                return "You already have a playlist with that name."
            if "playlist_song" in lower_msg or (
                "primary" in lower_msg and "position" not in lower_msg
            ):
                return "That duplicate entry already exists (for example, song already added)."
            if "position" in lower_msg:
                return "Track position conflict in playlist. Please try reordering again."
            return "A duplicate record already exists."

        if code == 1451:
            return (
                "Cannot delete or modify this record because other records still "
                "reference it."
            )
        if code == 1452:
            return (
                "The referenced item does not exist or is no longer available."
            )

        return f"Database integrity error: {msg}"

    if isinstance(exc, pymysql.err.DatabaseError):
        code = exc.args[0] if exc.args else None
        msg = str(exc.args[1]) if len(exc.args) > 1 else str(exc)

        if code == 1644:
            # Trigger SIGNAL SQLSTATE '45000'
            return msg
        if code in (3819, 4025):
            if "duration" in msg.lower():
                return "Duration must be valid (song duration > 0, play duration >= 0)."
            return "The submitted value violates a database constraint."

        return f"Database error: {msg}"

    return "An unexpected database error occurred."


def check_connection():
    """Run read-only diagnostics against the existing music_app schema."""
    expected_tables = {
        "users",
        "artist",
        "artist_social_link",
        "album",
        "genre",
        "song",
        "playlist",
        "listening_history",
        "playlist_song",
        "favourite",
        "song_genre",
        "song_artist",
        "audit_log",
    }

    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT DATABASE() AS db_name, VERSION() AS db_version")
        server_info = cursor.fetchone()

        cursor.execute(
            """
            SELECT TABLE_NAME
            FROM information_schema.TABLES
            WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE'
            """,
            (Config.DB_NAME,),
        )
        found_tables = {row["TABLE_NAME"] for row in cursor.fetchall()}
        missing_tables = sorted(expected_tables - found_tables)

        cursor.execute(
            """
            SELECT TABLE_NAME
            FROM information_schema.VIEWS
            WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
            """,
            (Config.DB_NAME, "playlist_summary"),
        )
        has_playlist_summary = cursor.fetchone() is not None

        cursor.execute(
            """
            SELECT ROUTINE_NAME
            FROM information_schema.ROUTINES
            WHERE ROUTINE_SCHEMA = %s
              AND ROUTINE_TYPE = 'PROCEDURE'
              AND ROUTINE_NAME = %s
            """,
            (Config.DB_NAME, "add_to_playlist"),
        )
        has_add_to_playlist = cursor.fetchone() is not None

        cursor.execute(
            """
            SELECT user_id, name, email, role, status,
                   (password_hash = 'REPLACE_WITH_HASH') AS needs_password_setup
            FROM users
            WHERE role = 'ADMIN'
            """
        )
        admin_row = cursor.fetchone()

        return {
            "connected": True,
            "db_name": server_info["db_name"],
            "db_version": server_info["db_version"],
            "missing_tables": missing_tables,
            "has_playlist_summary": has_playlist_summary,
            "has_add_to_playlist": has_add_to_playlist,
            "admin": admin_row,
        }
    finally:
        cursor.close()
        conn.close()
