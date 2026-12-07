"""Server-side authentication, password checks, and role/status guards."""

from functools import wraps
from flask import flash, g, jsonify, redirect, request, session, url_for
from werkzeug.security import check_password_hash
from music_app.db import format_db_error, query_one


CLIENT_SESSION_KEY = "client_user_id"
ADMIN_SESSION_KEY = "admin_user_id"


def verify_password_safe(stored_hash, plain_password):
    """Safely verify a Werkzeug password hash without raising on legacy/placeholder strings."""
    if not stored_hash or not plain_password:
        return False
    if stored_hash == "REPLACE_WITH_HASH" or "$" not in stored_hash:
        return False
    try:
        return check_password_hash(stored_hash, plain_password)
    except ValueError:
        return False


def _wants_json():
    return (
        request.is_json
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def _fetch_user_by_id(user_id):
    return query_one(
        "SELECT user_id, name, email, role, status, created_at FROM users WHERE user_id = %s",
        (user_id,),
    )


def get_current_client():
    """Return the active USER record for the current client session, or None."""
    user_id = session.get(CLIENT_SESSION_KEY)
    if not user_id:
        return None
    user = _fetch_user_by_id(user_id)
    if not user or user["role"] != "USER" or user["status"] != "ACTIVE":
        return None
    return user


def get_current_admin():
    """Return the active ADMIN record for the current admin session, or None."""
    user_id = session.get(ADMIN_SESSION_KEY)
    if not user_id:
        return None
    user = _fetch_user_by_id(user_id)
    if not user or user["role"] != "ADMIN" or user["status"] != "ACTIVE":
        return None
    return user


def client_required(view):
    """Protect client routes: require authenticated, non-blocked USER role verified from DB."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        user_id = session.get(CLIENT_SESSION_KEY)
        if not user_id:
            if _wants_json():
                return jsonify({"error": "Authentication required."}), 401
            flash("Please sign in to access your music library.", "warning")
            return redirect(url_for("client.login"))

        try:
            user = _fetch_user_by_id(user_id)
        except Exception as exc:
            if _wants_json():
                return jsonify({"error": format_db_error(exc)}), 503
            flash(format_db_error(exc), "danger")
            return redirect(url_for("client.login"))

        if not user or user["role"] != "USER":
            session.pop(CLIENT_SESSION_KEY, None)
            if _wants_json():
                return jsonify({"error": "Client access required."}), 403
            flash("Please sign in with a user account.", "danger")
            return redirect(url_for("client.login"))

        if user["status"] != "ACTIVE":
            session.pop(CLIENT_SESSION_KEY, None)
            msg = "Your account has been blocked by an administrator."
            if _wants_json():
                return jsonify({"error": msg}), 403
            flash(msg, "danger")
            return redirect(url_for("client.login"))

        g.current_client = user
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    """Protect admin routes: require authenticated, active ADMIN role verified from DB."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        user_id = session.get(ADMIN_SESSION_KEY)
        if not user_id:
            if _wants_json():
                return jsonify({"error": "Admin authentication required."}), 401
            flash("Please sign in to the Admin Studio.", "warning")
            return redirect(url_for("admin.login"))

        try:
            user = _fetch_user_by_id(user_id)
        except Exception as exc:
            if _wants_json():
                return jsonify({"error": format_db_error(exc)}), 503
            flash(format_db_error(exc), "danger")
            return redirect(url_for("admin.login"))

        if not user or user["role"] != "ADMIN" or user["status"] != "ACTIVE":
            session.pop(ADMIN_SESSION_KEY, None)
            if _wants_json():
                return jsonify({"error": "Administrator access required."}), 403
            flash("Administrator access is required.", "danger")
            return redirect(url_for("admin.login"))

        g.current_admin = user
        return view(*args, **kwargs)

    return wrapped
