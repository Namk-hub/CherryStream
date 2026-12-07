"""CSRF token generation and validation for all forms and state-changing requests."""

import hmac
import secrets
from flask import abort, flash, jsonify, redirect, request, session, url_for

SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def generate_csrf_token():
    """Return the per-session CSRF token, creating one if absent."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def _extract_request_token():
    """Read CSRF token from form data, headers, or JSON payload."""
    token = request.form.get("csrf_token")
    if token:
        return token
    token = request.headers.get("X-CSRFToken") or request.headers.get("X-CSRF-Token")
    if token:
        return token
    if request.is_json:
        data = request.get_json(silent=True) or {}
        if isinstance(data, dict):
            return data.get("csrf_token")
    return None


def _wants_json_response():
    return (
        request.is_json
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def init_csrf(app):
    """Attach CSRF protection to a Flask application."""
    app.jinja_env.globals["csrf_token"] = generate_csrf_token

    @app.before_request
    def _verify_csrf():
        if not app.config.get("WTF_CSRF_ENABLED", True):
            return None
        if request.method in SAFE_METHODS:
            return None

        session_token = session.get("_csrf_token")
        submitted_token = _extract_request_token()

        if (
            not session_token
            or not submitted_token
            or not hmac.compare_digest(str(session_token), str(submitted_token))
        ):
            if _wants_json_response():
                return jsonify({"error": "Invalid or missing CSRF token."}), 400
            flash("Your form session expired or is invalid. Please try again.", "danger")
            if request.path.startswith("/admin"):
                return redirect(request.referrer or url_for("admin.login"))
            return redirect(request.referrer or url_for("client.login"))

        return None
