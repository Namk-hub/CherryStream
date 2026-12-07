"""Flask application factory for CherryStream."""

from pathlib import Path
from flask import Flask, flash, jsonify, redirect, render_template, request, url_for
from music_app.config import Config
from music_app.csrf import init_csrf
from music_app.routes.admin import admin_bp
from music_app.routes.client import client_bp
from music_app.utils import format_duration


def create_app(config_object=Config):
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.config.from_object(config_object)

    if not app.config.get("SECRET_KEY"):
        raise RuntimeError(
            "SECRET_KEY is not set. Configure SECRET_KEY in your .env file."
        )

    songs_dir = Path(app.config["UPLOAD_FOLDER"]) / app.config["SONGS_SUBDIR"]
    songs_dir.mkdir(parents=True, exist_ok=True)
    covers_dir = Path(app.config["UPLOAD_FOLDER"]) / app.config.get("COVERS_SUBDIR", "covers")
    covers_dir.mkdir(parents=True, exist_ok=True)

    app.jinja_env.filters["duration"] = format_duration

    init_csrf(app)

    app.register_blueprint(client_bp)
    app.register_blueprint(admin_bp)

    @app.errorhandler(413)
    def file_too_large(_err):
        max_mb = app.config.get("MAX_UPLOAD_MB", 25)
        msg = f"Uploaded file exceeds the {max_mb} MB size limit."
        if request.is_json or "application/json" in request.headers.get("Accept", ""):
            return jsonify({"error": msg}), 413
        flash(msg, "danger")
        if request.path.startswith("/admin"):
            return redirect(request.referrer or url_for("admin.dashboard"))
        return redirect(request.referrer or url_for("client.home"))

    @app.errorhandler(404)
    def not_found(_err):
        if request.path.startswith("/admin"):
            return render_template("admin/error.html", code=404, message="Admin page not found."), 404
        return render_template("client/error.html", code=404, message="Page not found."), 404

    @app.errorhandler(500)
    def internal_error(_err):
        if request.path.startswith("/admin"):
            return render_template("admin/error.html", code=500, message="An unexpected server error occurred."), 500
        return render_template("client/error.html", code=500, message="An unexpected server error occurred."), 500

    return app
