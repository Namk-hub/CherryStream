"""Admin blueprint: authentication, catalog CRUD, audio upload, moderation, reports, and audit log."""

from flask import (
    Blueprint,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from music_app.auth import ADMIN_SESSION_KEY, admin_required, get_current_admin, verify_password_safe
from music_app.db import (
    execute_write,
    format_db_error,
    query_all,
    query_one,
    transaction,
)
from music_app.media import (
    MediaUploadError,
    audio_file_exists,
    cover_file_exists,
    delete_audio_file,
    delete_cover_file,
    save_uploaded_audio,
    save_uploaded_cover,
    send_audio_response,
    send_cover_response,
)
from music_app.utils import normalize_http_url, parse_optional_int, parse_positive_int

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.context_processor
def inject_admin_context():
    return {"current_admin": getattr(g, "current_admin", None)}


def _parse_song_form():
    """Extract and validate song metadata, genres, and artist roles from form data."""
    title = request.form.get("title", "").strip()
    duration = parse_positive_int(request.form.get("duration"))
    release_date = request.form.get("release_date", "").strip() or None
    album_id = parse_optional_int(request.form.get("album_id"))

    genre_ids = []
    for raw_gid in request.form.getlist("genre_ids"):
        gid = parse_positive_int(raw_gid)
        if gid and gid not in genre_ids:
            genre_ids.append(gid)

    artist_roles = {}
    for raw_aid in request.form.getlist("featured_artist_ids"):
        aid = parse_positive_int(raw_aid)
        if aid:
            artist_roles[aid] = "FEATURED"
    for raw_aid in request.form.getlist("primary_artist_ids"):
        aid = parse_positive_int(raw_aid)
        if aid:
            artist_roles[aid] = "PRIMARY"

    errors = []
    if not title or len(title) > 150:
        errors.append("Song title is required (1-150 characters).")
    if duration is None:
        errors.append("Duration must be a positive whole number of seconds (> 0).")
    if not genre_ids:
        errors.append("Select at least one genre for this song.")
    if not artist_roles:
        errors.append("Select at least one primary or featured artist for this song.")

    return {
        "title": title,
        "duration": duration,
        "release_date": release_date,
        "album_id": album_id,
        "genre_ids": genre_ids,
        "artist_roles": artist_roles,
        "errors": errors,
    }


def _load_song_form_options():
    albums = query_all("SELECT album_id, album_name FROM album ORDER BY album_name")
    artists = query_all("SELECT artist_id, artist_name, country FROM artist ORDER BY artist_name")
    genres = query_all("SELECT genre_id, genre_name FROM genre ORDER BY genre_name")
    return albums, artists, genres


def _parse_social_links(raw_text):
    """Parse newline-separated social URLs, returning (unique_urls, invalid_lines)."""
    urls = []
    invalid = []
    for line in (raw_text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        normalized = normalize_http_url(stripped)
        if not normalized:
            invalid.append(stripped)
        elif normalized not in urls:
            urls.append(normalized)
    return urls, invalid


# ---------- Authentication ----------

@admin_bp.route("/login", methods=["GET", "POST"])
def login():
    try:
        if get_current_admin():
            return redirect(url_for("admin.dashboard"))
    except Exception as exc:
        flash(format_db_error(exc), "danger")

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Admin email and password are required.", "danger")
            return render_template("admin/login.html", email=email)

        try:
            user = query_one(
                """
                SELECT user_id, name, email, password_hash, role, status
                FROM users
                WHERE email = %s
                """,
                (email,),
            )
        except Exception as exc:
            flash(format_db_error(exc), "danger")
            return render_template("admin/login.html", email=email)

        if user and user["role"] == "ADMIN" and user["password_hash"] == "REPLACE_WITH_HASH":
            flash(
                "Admin password has not been configured yet. Run 'python set_admin_password.py' first.",
                "warning",
            )
            return render_template("admin/login.html", email=email)

        if not user or not verify_password_safe(user["password_hash"], password):
            flash("Invalid administrator credentials.", "danger")
            return render_template("admin/login.html", email=email)

        if user["role"] != "ADMIN":
            flash("Access denied. This login is restricted to administrators.", "danger")
            return render_template("admin/login.html", email=email)

        if user["status"] != "ACTIVE":
            flash("This administrator account is not active.", "danger")
            return render_template("admin/login.html", email=email)

        session[ADMIN_SESSION_KEY] = user["user_id"]
        flash(f"Signed in as {user['name']}.", "success")
        return redirect(url_for("admin.dashboard"))

    return render_template("admin/login.html", email="")


@admin_bp.route("/logout", methods=["POST"])
def logout():
    session.pop(ADMIN_SESSION_KEY, None)
    flash("Signed out of Admin Studio.", "info")
    return redirect(url_for("admin.login"))


# ---------- Dashboard ----------

@admin_bp.route("/")
@admin_required
def dashboard():
    try:
        stats = query_one(
            """
            SELECT
                (SELECT COUNT(*) FROM song) AS song_count,
                (SELECT COUNT(*) FROM album) AS album_count,
                (SELECT COUNT(*) FROM artist) AS artist_count,
                (SELECT COUNT(*) FROM genre) AS genre_count,
                (SELECT COUNT(*) FROM users WHERE role = 'USER' AND status = 'ACTIVE') AS active_users,
                (SELECT COUNT(*) FROM users WHERE role = 'USER' AND status = 'BLOCKED') AS blocked_users,
                (SELECT COUNT(*) FROM playlist) AS playlist_count,
                (SELECT COUNT(*) FROM listening_history) AS play_count
            """
        )
        all_paths = query_all("SELECT song_id, file_path FROM song")
        missing_audio_count = sum(
            1 for row in all_paths if not audio_file_exists(row["file_path"])
        )
        recent_logs = query_all(
            """
            SELECT log_id, action, table_name, record_id, logged_at
            FROM audit_log
            ORDER BY log_id DESC
            LIMIT 8
            """
        )
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        stats = {}
        missing_audio_count = 0
        recent_logs = []

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        missing_audio_count=missing_audio_count,
        recent_logs=recent_logs,
    )


# ---------- Songs & Audio Upload ----------

@admin_bp.route("/songs")
@admin_required
def songs():
    search = request.args.get("q", "").strip()
    filter_missing = request.args.get("missing") == "1"

    try:
        params = []
        where_clause = ""
        if search:
            where_clause = "WHERE s.title LIKE %s OR al.album_name LIKE %s OR ar.artist_name LIKE %s"
            like_val = f"%{search}%"
            params.extend([like_val, like_val, like_val])

        rows = query_all(
            f"""
            SELECT s.song_id, s.title, s.duration, s.release_date, s.file_path, s.album_id,
                   s.cover_path, al.cover_path AS album_cover_path,
                   COALESCE(al.album_name, 'Single') AS album_name,
                   GROUP_CONCAT(DISTINCT CONCAT(ar.artist_name, ' (', sa.role, ')')
                                ORDER BY sa.role, ar.artist_name SEPARATOR ', ') AS artists,
                   GROUP_CONCAT(DISTINCT g.genre_name ORDER BY g.genre_name SEPARATOR ', ') AS genres
            FROM song s
            LEFT JOIN album al ON al.album_id = s.album_id
            LEFT JOIN song_artist sa ON sa.song_id = s.song_id
            LEFT JOIN artist ar ON ar.artist_id = sa.artist_id
            LEFT JOIN song_genre sg ON sg.song_id = s.song_id
            LEFT JOIN genre g ON g.genre_id = sg.genre_id
            {where_clause}
            GROUP BY s.song_id, s.title, s.duration, s.release_date, s.file_path,
                     s.album_id, s.cover_path, al.cover_path, al.album_name
            ORDER BY s.song_id ASC
            """,
            tuple(params),
        )
        for row in rows:
            row["audio_exists"] = audio_file_exists(row["file_path"])
            row["cover_exists"] = cover_file_exists(row["cover_path"]) or cover_file_exists(
                row["album_cover_path"]
            )
        if filter_missing:
            rows = [row for row in rows if not row["audio_exists"]]
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        rows = []

    return render_template(
        "admin/songs.html",
        songs=rows,
        search=search,
        filter_missing=filter_missing,
    )


@admin_bp.route("/songs/add", methods=["GET", "POST"])
@admin_required
def add_song():
    try:
        albums, artists, genres = _load_song_form_options()
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        return redirect(url_for("admin.songs"))

    if request.method == "POST":
        parsed = _parse_song_form()
        uploaded_file = request.files.get("audio_file")
        uploaded_cover = request.files.get("cover_file")
        if not uploaded_file or not uploaded_file.filename:
            parsed["errors"].append("Please upload an audio file for the new song.")

        if parsed["errors"]:
            for err in parsed["errors"]:
                flash(err, "danger")
            return render_template(
                "admin/song_form.html",
                mode="add",
                song=None,
                form_data=parsed,
                albums=albums,
                artists=artists,
                genres=genres,
                audio_exists=False,
                cover_exists=False,
            )

        new_file_path = None
        new_cover_path = None
        try:
            new_file_path = save_uploaded_audio(uploaded_file)
            if uploaded_cover and uploaded_cover.filename:
                new_cover_path = save_uploaded_cover(uploaded_cover)

            with transaction() as (_, cursor):
                cursor.execute(
                    """
                    INSERT INTO song (title, duration, release_date, file_path, album_id, cover_path)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        parsed["title"],
                        parsed["duration"],
                        parsed["release_date"],
                        new_file_path,
                        parsed["album_id"],
                        new_cover_path,
                    ),
                )
                song_id = cursor.lastrowid
                for gid in parsed["genre_ids"]:
                    cursor.execute(
                        "INSERT INTO song_genre (song_id, genre_id) VALUES (%s, %s)",
                        (song_id, gid),
                    )
                for aid, role in parsed["artist_roles"].items():
                    cursor.execute(
                        "INSERT INTO song_artist (song_id, artist_id, role) VALUES (%s, %s, %s)",
                        (song_id, aid, role),
                    )

            flash(f"Song '{parsed['title']}' added with audio uploaded.", "success")
            return redirect(url_for("admin.songs"))
        except MediaUploadError as exc:
            if new_file_path:
                delete_audio_file(new_file_path)
            if new_cover_path:
                delete_cover_file(new_cover_path)
            flash(str(exc), "danger")
        except Exception as exc:
            if new_file_path:
                delete_audio_file(new_file_path)
            if new_cover_path:
                delete_cover_file(new_cover_path)
            flash(format_db_error(exc), "danger")

        return render_template(
            "admin/song_form.html",
            mode="add",
            song=None,
            form_data=parsed,
            albums=albums,
            artists=artists,
            genres=genres,
            audio_exists=False,
            cover_exists=False,
        )

    empty_form = {
        "title": "",
        "duration": "",
        "release_date": "",
        "album_id": None,
        "genre_ids": [],
        "artist_roles": {},
    }
    return render_template(
        "admin/song_form.html",
        mode="add",
        song=None,
        form_data=empty_form,
        albums=albums,
        artists=artists,
        genres=genres,
        audio_exists=False,
        cover_exists=False,
    )


@admin_bp.route("/songs/<int:song_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_song(song_id):
    try:
        song = query_one(
            """
            SELECT song_id, title, duration, release_date, file_path, album_id, cover_path
            FROM song
            WHERE song_id = %s
            """,
            (song_id,),
        )
        if not song:
            flash("Song not found.", "warning")
            return redirect(url_for("admin.songs"))

        albums, artists, genres = _load_song_form_options()
        current_genres = [
            row["genre_id"]
            for row in query_all("SELECT genre_id FROM song_genre WHERE song_id = %s", (song_id,))
        ]
        current_artist_roles = {
            row["artist_id"]: row["role"]
            for row in query_all("SELECT artist_id, role FROM song_artist WHERE song_id = %s", (song_id,))
        }
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        return redirect(url_for("admin.songs"))

    has_audio = audio_file_exists(song["file_path"])
    has_cover = cover_file_exists(song["cover_path"])

    if request.method == "POST":
        parsed = _parse_song_form()
        if parsed["errors"]:
            for err in parsed["errors"]:
                flash(err, "danger")
            return render_template(
                "admin/song_form.html",
                mode="edit",
                song=song,
                form_data=parsed,
                albums=albums,
                artists=artists,
                genres=genres,
                audio_exists=has_audio,
                cover_exists=has_cover,
            )

        uploaded_file = request.files.get("audio_file")
        uploaded_cover = request.files.get("cover_file")
        new_file_path = None
        new_cover_path = None
        old_file_path = song["file_path"]
        old_cover_path = song["cover_path"]

        try:
            if uploaded_file and uploaded_file.filename:
                new_file_path = save_uploaded_audio(uploaded_file)
            if uploaded_cover and uploaded_cover.filename:
                new_cover_path = save_uploaded_cover(uploaded_cover)

            target_file_path = new_file_path or old_file_path
            target_cover_path = new_cover_path or old_cover_path

            with transaction() as (_, cursor):
                cursor.execute(
                    """
                    UPDATE song
                    SET title = %s, duration = %s, release_date = %s,
                        file_path = %s, album_id = %s, cover_path = %s
                    WHERE song_id = %s
                    """,
                    (
                        parsed["title"],
                        parsed["duration"],
                        parsed["release_date"],
                        target_file_path,
                        parsed["album_id"],
                        target_cover_path,
                        song_id,
                    ),
                )
                cursor.execute("DELETE FROM song_genre WHERE song_id = %s", (song_id,))
                for gid in parsed["genre_ids"]:
                    cursor.execute(
                        "INSERT INTO song_genre (song_id, genre_id) VALUES (%s, %s)",
                        (song_id, gid),
                    )
                cursor.execute("DELETE FROM song_artist WHERE song_id = %s", (song_id,))
                for aid, role in parsed["artist_roles"].items():
                    cursor.execute(
                        "INSERT INTO song_artist (song_id, artist_id, role) VALUES (%s, %s, %s)",
                        (song_id, aid, role),
                    )

            if new_file_path and old_file_path and new_file_path != old_file_path:
                delete_audio_file(old_file_path)
            if new_cover_path and old_cover_path and new_cover_path != old_cover_path:
                delete_cover_file(old_cover_path)

            flash(f"Song '{parsed['title']}' updated successfully.", "success")
            return redirect(url_for("admin.songs"))
        except MediaUploadError as exc:
            if new_file_path:
                delete_audio_file(new_file_path)
            if new_cover_path:
                delete_cover_file(new_cover_path)
            flash(str(exc), "danger")
        except Exception as exc:
            if new_file_path:
                delete_audio_file(new_file_path)
            if new_cover_path:
                delete_cover_file(new_cover_path)
            flash(format_db_error(exc), "danger")

        return render_template(
            "admin/song_form.html",
            mode="edit",
            song=song,
            form_data=parsed,
            albums=albums,
            artists=artists,
            genres=genres,
            audio_exists=has_audio,
            cover_exists=has_cover,
        )

    form_data = {
        "title": song["title"],
        "duration": song["duration"],
        "release_date": song["release_date"].isoformat() if song["release_date"] else "",
        "album_id": song["album_id"],
        "genre_ids": current_genres,
        "artist_roles": current_artist_roles,
    }
    return render_template(
        "admin/song_form.html",
        mode="edit",
        song=song,
        form_data=form_data,
        albums=albums,
        artists=artists,
        genres=genres,
        audio_exists=has_audio,
        cover_exists=has_cover,
    )


@admin_bp.route("/songs/<int:song_id>/delete", methods=["POST"])
@admin_required
def delete_song(song_id):
    try:
        song = query_one(
            "SELECT song_id, title, file_path, cover_path FROM song WHERE song_id = %s",
            (song_id,),
        )
        if not song:
            flash("Song not found.", "warning")
            return redirect(url_for("admin.songs"))

        with transaction() as (_, cursor):
            cursor.execute("DELETE FROM song WHERE song_id = %s", (song_id,))

        delete_audio_file(song["file_path"])
        if song["cover_path"]:
            delete_cover_file(song["cover_path"])
        flash(f"Song '{song['title']}' deleted.", "success")
    except Exception as exc:
        flash(format_db_error(exc), "danger")
    return redirect(url_for("admin.songs"))


@admin_bp.route("/songs/<int:song_id>/audio")
@admin_required
def song_audio(song_id):
    try:
        song = query_one("SELECT song_id, title, file_path FROM song WHERE song_id = %s", (song_id,))
    except Exception as exc:
        return jsonify({"error": format_db_error(exc)}), 503

    if not song:
        return jsonify({"error": "Song not found."}), 404

    response = send_audio_response(song["file_path"])
    if response is None:
        return jsonify(
            {
                "error": (
                    f"Audio file is missing on disk ({song['file_path']}). "
                    "Edit the song to upload an audio file."
                )
            }
        ), 404
    return response


@admin_bp.route("/covers/<entity>/<int:record_id>")
@admin_required
def cover_image(entity, record_id):
    cover_path = None
    if entity == "song":
        row = query_one(
            """
            SELECT s.cover_path, al.cover_path AS album_cover_path
            FROM song s
            LEFT JOIN album al ON al.album_id = s.album_id
            WHERE s.song_id = %s
            """,
            (record_id,),
        )
        if row:
            cover_path = row["cover_path"] or row["album_cover_path"]
    elif entity == "album":
        row = query_one("SELECT cover_path FROM album WHERE album_id = %s", (record_id,))
        if row:
            cover_path = row["cover_path"]

    response = send_cover_response(cover_path)
    if response is None:
        return ("", 404)
    return response


# ---------- Albums ----------

@admin_bp.route("/albums")
@admin_required
def albums():
    try:
        rows = query_all(
            """
            SELECT al.album_id, al.album_name, al.release_date, al.cover_path,
                   COUNT(s.song_id) AS song_count
            FROM album al
            LEFT JOIN song s ON s.album_id = al.album_id
            GROUP BY al.album_id, al.album_name, al.release_date, al.cover_path
            ORDER BY al.album_id ASC
            """
        )
        for row in rows:
            row["cover_exists"] = cover_file_exists(row["cover_path"])
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        rows = []
    return render_template("admin/albums.html", albums=rows)


@admin_bp.route("/albums/add", methods=["POST"])
@admin_required
def add_album():
    album_name = request.form.get("album_name", "").strip()
    release_date = request.form.get("release_date", "").strip() or None
    uploaded_cover = request.files.get("cover_file")

    if not album_name or len(album_name) > 150:
        flash("Album name is required (1-150 characters).", "danger")
        return redirect(url_for("admin.albums"))

    new_cover_path = None
    try:
        if uploaded_cover and uploaded_cover.filename:
            new_cover_path = save_uploaded_cover(uploaded_cover)

        execute_write(
            "INSERT INTO album (album_name, release_date, cover_path) VALUES (%s, %s, %s)",
            (album_name, release_date, new_cover_path),
        )
        flash(f"Album '{album_name}' created.", "success")
    except MediaUploadError as exc:
        if new_cover_path:
            delete_cover_file(new_cover_path)
        flash(str(exc), "danger")
    except Exception as exc:
        if new_cover_path:
            delete_cover_file(new_cover_path)
        flash(format_db_error(exc), "danger")
    return redirect(url_for("admin.albums"))


@admin_bp.route("/albums/<int:album_id>/edit", methods=["POST"])
@admin_required
def edit_album(album_id):
    album_name = request.form.get("album_name", "").strip()
    release_date = request.form.get("release_date", "").strip() or None
    uploaded_cover = request.files.get("cover_file")

    if not album_name or len(album_name) > 150:
        flash("Album name is required (1-150 characters).", "danger")
        return redirect(url_for("admin.albums"))

    new_cover_path = None
    try:
        existing = query_one("SELECT cover_path FROM album WHERE album_id = %s", (album_id,))
        if not existing:
            flash("Album not found.", "warning")
            return redirect(url_for("admin.albums"))

        old_cover_path = existing["cover_path"]
        if uploaded_cover and uploaded_cover.filename:
            new_cover_path = save_uploaded_cover(uploaded_cover)

        target_cover = new_cover_path or old_cover_path
        execute_write(
            "UPDATE album SET album_name = %s, release_date = %s, cover_path = %s WHERE album_id = %s",
            (album_name, release_date, target_cover, album_id),
        )
        if new_cover_path and old_cover_path and new_cover_path != old_cover_path:
            delete_cover_file(old_cover_path)

        flash(f"Album '{album_name}' updated.", "success")
    except MediaUploadError as exc:
        if new_cover_path:
            delete_cover_file(new_cover_path)
        flash(str(exc), "danger")
    except Exception as exc:
        if new_cover_path:
            delete_cover_file(new_cover_path)
        flash(format_db_error(exc), "danger")
    return redirect(url_for("admin.albums"))


@admin_bp.route("/albums/<int:album_id>/delete", methods=["POST"])
@admin_required
def delete_album(album_id):
    try:
        row = query_one("SELECT cover_path FROM album WHERE album_id = %s", (album_id,))
        if not row:
            flash("Album not found.", "warning")
            return redirect(url_for("admin.albums"))

        execute_write("DELETE FROM album WHERE album_id = %s", (album_id,))
        if row["cover_path"]:
            delete_cover_file(row["cover_path"])
        flash("Album deleted. Any linked songs are now marked as Singles.", "success")
    except Exception as exc:
        flash(format_db_error(exc), "danger")
    return redirect(url_for("admin.albums"))


# ---------- Artists & Social Links ----------

@admin_bp.route("/artists")
@admin_required
def artists():
    try:
        rows = query_all(
            """
            SELECT ar.artist_id, ar.artist_name, ar.country,
                   COUNT(DISTINCT sa.song_id) AS song_count,
                   GROUP_CONCAT(DISTINCT asl.link ORDER BY asl.link SEPARATOR '\n') AS social_links
            FROM artist ar
            LEFT JOIN song_artist sa ON sa.artist_id = ar.artist_id
            LEFT JOIN artist_social_link asl ON asl.artist_id = ar.artist_id
            GROUP BY ar.artist_id, ar.artist_name, ar.country
            ORDER BY ar.artist_id ASC
            """
        )
        for row in rows:
            row["links_list"] = (
                [lnk for lnk in row["social_links"].split("\n") if lnk]
                if row["social_links"]
                else []
            )
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        rows = []
    return render_template("admin/artists.html", artists=rows)


@admin_bp.route("/artists/add", methods=["GET", "POST"])
@admin_required
def add_artist():
    if request.method == "POST":
        artist_name = request.form.get("artist_name", "").strip()
        country = request.form.get("country", "").strip() or None
        raw_links = request.form.get("social_links", "")
        links, invalid_links = _parse_social_links(raw_links)

        errors = []
        if not artist_name or len(artist_name) > 120:
            errors.append("Artist name is required (1-120 characters).")
        if country and len(country) > 60:
            errors.append("Country must be 60 characters or fewer.")
        if invalid_links:
            errors.append(
                "Each social link must be a valid http:// or https:// URL: "
                + ", ".join(invalid_links)
            )
        if any(len(lnk) > 255 for lnk in links):
            errors.append("Social links must be 255 characters or fewer.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template(
                "admin/artist_form.html",
                mode="add",
                artist=None,
                artist_name=artist_name,
                country=country or "",
                social_links_text=raw_links,
            )

        try:
            with transaction() as (_, cursor):
                cursor.execute(
                    "INSERT INTO artist (artist_name, country) VALUES (%s, %s)",
                    (artist_name, country),
                )
                artist_id = cursor.lastrowid
                for link in links:
                    cursor.execute(
                        "INSERT INTO artist_social_link (artist_id, link) VALUES (%s, %s)",
                        (artist_id, link),
                    )
            flash(f"Artist '{artist_name}' added.", "success")
            return redirect(url_for("admin.artists"))
        except Exception as exc:
            flash(format_db_error(exc), "danger")
            return render_template(
                "admin/artist_form.html",
                mode="add",
                artist=None,
                artist_name=artist_name,
                country=country or "",
                social_links_text=raw_links,
            )

    return render_template(
        "admin/artist_form.html",
        mode="add",
        artist=None,
        artist_name="",
        country="",
        social_links_text="",
    )


@admin_bp.route("/artists/<int:artist_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_artist(artist_id):
    try:
        artist = query_one(
            "SELECT artist_id, artist_name, country FROM artist WHERE artist_id = %s",
            (artist_id,),
        )
        if not artist:
            flash("Artist not found.", "warning")
            return redirect(url_for("admin.artists"))
        existing_links = query_all(
            "SELECT link FROM artist_social_link WHERE artist_id = %s ORDER BY link",
            (artist_id,),
        )
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        return redirect(url_for("admin.artists"))

    if request.method == "POST":
        artist_name = request.form.get("artist_name", "").strip()
        country = request.form.get("country", "").strip() or None
        raw_links = request.form.get("social_links", "")
        links, invalid_links = _parse_social_links(raw_links)

        errors = []
        if not artist_name or len(artist_name) > 120:
            errors.append("Artist name is required (1-120 characters).")
        if country and len(country) > 60:
            errors.append("Country must be 60 characters or fewer.")
        if invalid_links:
            errors.append(
                "Each social link must be a valid http:// or https:// URL: "
                + ", ".join(invalid_links)
            )
        if any(len(lnk) > 255 for lnk in links):
            errors.append("Social links must be 255 characters or fewer.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return render_template(
                "admin/artist_form.html",
                mode="edit",
                artist=artist,
                artist_name=artist_name,
                country=country or "",
                social_links_text=raw_links,
            )

        try:
            with transaction() as (_, cursor):
                cursor.execute(
                    "UPDATE artist SET artist_name = %s, country = %s WHERE artist_id = %s",
                    (artist_name, country, artist_id),
                )
                cursor.execute(
                    "DELETE FROM artist_social_link WHERE artist_id = %s",
                    (artist_id,),
                )
                for link in links:
                    cursor.execute(
                        "INSERT INTO artist_social_link (artist_id, link) VALUES (%s, %s)",
                        (artist_id, link),
                    )
            flash(f"Artist '{artist_name}' updated.", "success")
            return redirect(url_for("admin.artists"))
        except Exception as exc:
            flash(format_db_error(exc), "danger")
            return render_template(
                "admin/artist_form.html",
                mode="edit",
                artist=artist,
                artist_name=artist_name,
                country=country or "",
                social_links_text=raw_links,
            )

    links_text = "\n".join(row["link"] for row in existing_links)
    return render_template(
        "admin/artist_form.html",
        mode="edit",
        artist=artist,
        artist_name=artist["artist_name"],
        country=artist["country"] or "",
        social_links_text=links_text,
    )


@admin_bp.route("/artists/<int:artist_id>/delete", methods=["POST"])
@admin_required
def delete_artist(artist_id):
    try:
        res = execute_write("DELETE FROM artist WHERE artist_id = %s", (artist_id,))
        if res["rowcount"] == 0:
            flash("Artist not found.", "warning")
        else:
            flash("Artist deleted.", "success")
    except Exception as exc:
        flash(format_db_error(exc), "danger")
    return redirect(url_for("admin.artists"))


# ---------- Genres ----------

@admin_bp.route("/genres")
@admin_required
def genres():
    try:
        rows = query_all(
            """
            SELECT g.genre_id, g.genre_name, COUNT(sg.song_id) AS song_count
            FROM genre g
            LEFT JOIN song_genre sg ON sg.genre_id = g.genre_id
            GROUP BY g.genre_id, g.genre_name
            ORDER BY g.genre_name
            """
        )
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        rows = []
    return render_template("admin/genres.html", genres=rows)


@admin_bp.route("/genres/add", methods=["POST"])
@admin_required
def add_genre():
    genre_name = request.form.get("genre_name", "").strip()
    if not genre_name or len(genre_name) > 60:
        flash("Genre name is required (1-60 characters).", "danger")
        return redirect(url_for("admin.genres"))

    try:
        execute_write("INSERT INTO genre (genre_name) VALUES (%s)", (genre_name,))
        flash(f"Genre '{genre_name}' added.", "success")
    except Exception as exc:
        flash(format_db_error(exc), "danger")
    return redirect(url_for("admin.genres"))


@admin_bp.route("/genres/<int:genre_id>/edit", methods=["POST"])
@admin_required
def edit_genre(genre_id):
    genre_name = request.form.get("genre_name", "").strip()
    if not genre_name or len(genre_name) > 60:
        flash("Genre name is required (1-60 characters).", "danger")
        return redirect(url_for("admin.genres"))

    try:
        res = execute_write(
            "UPDATE genre SET genre_name = %s WHERE genre_id = %s",
            (genre_name, genre_id),
        )
        if res["rowcount"] == 0:
            flash("Genre not found.", "warning")
        else:
            flash(f"Genre updated to '{genre_name}'.", "success")
    except Exception as exc:
        flash(format_db_error(exc), "danger")
    return redirect(url_for("admin.genres"))


@admin_bp.route("/genres/<int:genre_id>/delete", methods=["POST"])
@admin_required
def delete_genre(genre_id):
    try:
        res = execute_write("DELETE FROM genre WHERE genre_id = %s", (genre_id,))
        if res["rowcount"] == 0:
            flash("Genre not found.", "warning")
        else:
            flash("Genre deleted.", "success")
    except Exception as exc:
        flash(format_db_error(exc), "danger")
    return redirect(url_for("admin.genres"))


# ---------- Users Moderation ----------

@admin_bp.route("/users")
@admin_required
def users():
    try:
        rows = query_all(
            """
            SELECT u.user_id, u.name, u.email, u.role, u.status, u.created_at,
                   COUNT(DISTINCT p.playlist_id) AS playlist_count,
                   COUNT(DISTINCT h.history_id) AS play_count
            FROM users u
            LEFT JOIN playlist p ON p.user_id = u.user_id
            LEFT JOIN listening_history h ON h.user_id = u.user_id
            GROUP BY u.user_id, u.name, u.email, u.role, u.status, u.created_at
            ORDER BY u.role ASC, u.created_at DESC
            """
        )
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        rows = []
    return render_template("admin/users.html", users=rows)


@admin_bp.route("/users/<int:user_id>/toggle-status", methods=["POST"])
@admin_required
def toggle_user_status(user_id):
    try:
        target = query_one(
            "SELECT user_id, name, email, role, status FROM users WHERE user_id = %s",
            (user_id,),
        )
        if not target:
            flash("User not found.", "warning")
            return redirect(url_for("admin.users"))

        if target["role"] == "ADMIN":
            flash("The administrator account cannot be blocked.", "danger")
            return redirect(url_for("admin.users"))

        new_status = "BLOCKED" if target["status"] == "ACTIVE" else "ACTIVE"
        execute_write(
            "UPDATE users SET status = %s WHERE user_id = %s",
            (new_status, user_id),
        )
        action_word = "blocked" if new_status == "BLOCKED" else "unblocked"
        flash(f"User '{target['email']}' has been {action_word}.", "success")
    except Exception as exc:
        flash(format_db_error(exc), "danger")
    return redirect(url_for("admin.users"))


# ---------- Reports & Audit Log ----------

@admin_bp.route("/reports")
@admin_required
def reports():
    try:
        top_songs = query_all(
            """
            SELECT s.song_id, s.title, COUNT(*) AS plays,
                   COALESCE(SUM(h.play_duration), 0) AS seconds_listened
            FROM listening_history h
            JOIN song s ON s.song_id = h.song_id
            GROUP BY s.song_id, s.title
            ORDER BY plays DESC, seconds_listened DESC
            LIMIT 10
            """
        )
        never_played = query_all(
            """
            SELECT s.song_id, s.title, s.duration, COALESCE(al.album_name, 'Single') AS album_name
            FROM song s
            LEFT JOIN album al ON al.album_id = s.album_id
            WHERE NOT EXISTS (
                SELECT 1 FROM listening_history h WHERE h.song_id = s.song_id
            )
            ORDER BY s.song_id DESC
            """
        )
        above_avg_songs = query_all(
            """
            SELECT s.song_id, s.title, s.duration,
                   (SELECT ROUND(AVG(duration), 1) FROM song) AS avg_duration
            FROM song s
            WHERE s.duration > (SELECT AVG(duration) FROM song)
            ORDER BY s.duration DESC
            """
        )
        popular_genres = query_all(
            """
            SELECT g.genre_id, g.genre_name, COUNT(*) AS song_count
            FROM genre g
            JOIN song_genre sg ON sg.genre_id = g.genre_id
            GROUP BY g.genre_id, g.genre_name
            HAVING COUNT(*) >= 2
            ORDER BY song_count DESC, g.genre_name
            """
        )
        playlist_summaries = query_all(
            """
            SELECT ps.playlist_id, ps.playlist_name, ps.user_id, ps.song_count, ps.total_duration,
                   u.name AS owner_name, u.email AS owner_email
            FROM playlist_summary ps
            JOIN users u ON u.user_id = ps.user_id
            ORDER BY ps.total_duration DESC, ps.playlist_name
            """
        )
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        top_songs = []
        never_played = []
        above_avg_songs = []
        popular_genres = []
        playlist_summaries = []

    return render_template(
        "admin/reports.html",
        top_songs=top_songs,
        never_played=never_played,
        above_avg_songs=above_avg_songs,
        popular_genres=popular_genres,
        playlist_summaries=playlist_summaries,
    )


@admin_bp.route("/audit-log")
@admin_required
def audit_log():
    action_filter = request.args.get("action", "").strip().upper()
    valid_actions = {"INSERT", "UPDATE", "DELETE"}

    try:
        if action_filter in valid_actions:
            logs = query_all(
                """
                SELECT log_id, action, table_name, record_id, logged_at
                FROM audit_log
                WHERE action = %s
                ORDER BY log_id DESC
                LIMIT 200
                """,
                (action_filter,),
            )
        else:
            action_filter = ""
            logs = query_all(
                """
                SELECT log_id, action, table_name, record_id, logged_at
                FROM audit_log
                ORDER BY log_id DESC
                LIMIT 200
                """
            )
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        logs = []

    return render_template(
        "admin/audit_log.html",
        logs=logs,
        action_filter=action_filter,
    )
