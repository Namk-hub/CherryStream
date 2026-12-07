"""Client blueprint: auth, browse/search, audio playback, playlists, favourites, history."""

import re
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
from werkzeug.security import generate_password_hash
from music_app.auth import CLIENT_SESSION_KEY, client_required, get_current_client, verify_password_safe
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
    delete_cover_file,
    save_uploaded_cover,
    send_audio_response,
    send_cover_response,
)
from music_app.utils import parse_optional_int, parse_positive_int

client_bp = Blueprint("client", __name__)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MIN_PASSWORD_LEN = 8


@client_bp.context_processor
def inject_client_context():
    client_user = getattr(g, "current_client", None)
    playlists = []
    if client_user:
        try:
            playlists = query_all(
                """
                SELECT playlist_id, playlist_name
                FROM playlist
                WHERE user_id = %s
                ORDER BY playlist_name
                """,
                (client_user["user_id"],),
            )
        except Exception:
            playlists = []
    return {
        "current_client": client_user,
        "sidebar_playlists": playlists,
    }


def _wants_json():
    return (
        request.is_json
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
    )


def _enrich_songs(rows):
    """Attach audio_exists and cover_exists flags to each song row."""
    for row in rows:
        row["audio_exists"] = audio_file_exists(row.get("file_path"))
        row["cover_exists"] = cover_file_exists(row.get("cover_path")) or cover_file_exists(
            row.get("album_cover_path")
        )
    return rows


def _enrich_playlists(rows):
    """Attach cover_exists flag to each playlist row."""
    for row in rows:
        row["cover_exists"] = cover_file_exists(row.get("cover_path"))
    return rows


def _fetch_songs_for_client(user_id, search_q="", genre_id=None, only_favourites=False):
    """Fetch catalog songs with album, artists, genres, and user's favourite flag."""
    conditions = []
    params = [user_id]

    if search_q:
        like_val = f"%{search_q}%"
        conditions.append(
            "(s.title LIKE %s OR al.album_name LIKE %s OR ar.artist_name LIKE %s OR g.genre_name LIKE %s)"
        )
        params.extend([like_val, like_val, like_val, like_val])

    if genre_id:
        conditions.append(
            "EXISTS (SELECT 1 FROM song_genre sgf WHERE sgf.song_id = s.song_id AND sgf.genre_id = %s)"
        )
        params.append(genre_id)

    if only_favourites:
        conditions.append("f.user_id IS NOT NULL")

    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    rows = query_all(
        f"""
        SELECT s.song_id, s.title, s.duration, s.release_date, s.file_path,
               s.cover_path, al.cover_path AS album_cover_path,
               COALESCE(al.album_name, 'Single') AS album_name,
               GROUP_CONCAT(DISTINCT ar.artist_name ORDER BY sa.role, ar.artist_name SEPARATOR ', ') AS artists,
               GROUP_CONCAT(DISTINCT g.genre_name ORDER BY g.genre_name SEPARATOR ', ') AS genres,
               MAX(CASE WHEN f.user_id IS NOT NULL THEN 1 ELSE 0 END) AS is_favourite,
               MAX(f.added_at) AS favourited_at
        FROM song s
        LEFT JOIN album al ON al.album_id = s.album_id
        LEFT JOIN song_artist sa ON sa.song_id = s.song_id
        LEFT JOIN artist ar ON ar.artist_id = sa.artist_id
        LEFT JOIN song_genre sg ON sg.song_id = s.song_id
        LEFT JOIN genre g ON g.genre_id = sg.genre_id
        LEFT JOIN favourite f ON f.song_id = s.song_id AND f.user_id = %s
        {where_sql}
        GROUP BY s.song_id, s.title, s.duration, s.release_date, s.file_path,
                 s.cover_path, al.cover_path, al.album_name
        ORDER BY {"favourited_at DESC," if only_favourites else ""} s.song_id ASC
        """,
        tuple(params),
    )
    return _enrich_songs(rows)


def _reorder_playlist_positions(cursor, playlist_id, ordered_song_ids):
    """Safely reorder playlist_song positions inside an active transaction respecting UNIQUE(playlist_id, position)."""
    if not ordered_song_ids:
        return

    cursor.execute(
        """
        SELECT song_id, position
        FROM playlist_song
        WHERE playlist_id = %s
        ORDER BY position ASC
        FOR UPDATE
        """,
        (playlist_id,),
    )
    existing = cursor.fetchall()
    if not existing:
        return

    offset = max(abs(row["position"]) for row in existing) + len(existing) + 10
    cursor.execute(
        """
        UPDATE playlist_song
        SET position = position + %s
        WHERE playlist_id = %s
        ORDER BY position DESC
        """,
        (offset, playlist_id),
    )
    for new_pos, sid in enumerate(ordered_song_ids, start=1):
        cursor.execute(
            """
            UPDATE playlist_song
            SET position = %s
            WHERE playlist_id = %s AND song_id = %s
            """,
            (new_pos, playlist_id, sid),
        )


# ---------- Authentication ----------

@client_bp.route("/login", methods=["GET", "POST"])
def login():
    try:
        if get_current_client():
            return redirect(url_for("client.home"))
    except Exception as exc:
        flash(format_db_error(exc), "danger")

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email or not password:
            flash("Email and password are required.", "danger")
            return render_template("client/login.html", email=email)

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
            return render_template("client/login.html", email=email)

        if not user or not verify_password_safe(user["password_hash"], password):
            flash("Invalid email or password.", "danger")
            return render_template("client/login.html", email=email)

        if user["role"] != "USER":
            flash(
                "Administrator accounts must sign in through the Admin Portal (/admin/login).",
                "warning",
            )
            return render_template("client/login.html", email=email)

        if user["status"] != "ACTIVE":
            flash("Your account has been blocked by an administrator.", "danger")
            return render_template("client/login.html", email=email)

        session[CLIENT_SESSION_KEY] = user["user_id"]
        flash(f"Welcome back, {user['name']}!", "success")
        return redirect(url_for("client.home"))

    return render_template("client/login.html", email="")


@client_bp.route("/register", methods=["GET", "POST"])
def register():
    try:
        if get_current_client():
            return redirect(url_for("client.home"))
    except Exception as exc:
        flash(format_db_error(exc), "danger")

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not name or len(name) > 100:
            flash("Please enter your name (1-100 characters).", "danger")
            return render_template("client/register.html", name=name, email=email)

        if not EMAIL_REGEX.match(email) or len(email) > 150:
            flash("Please enter a valid email address.", "danger")
            return render_template("client/register.html", name=name, email=email)

        if len(password) < MIN_PASSWORD_LEN:
            flash(
                f"Password must be at least {MIN_PASSWORD_LEN} characters long.",
                "danger",
            )
            return render_template("client/register.html", name=name, email=email)

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("client/register.html", name=name, email=email)

        password_hash = generate_password_hash(password)

        try:
            result = execute_write(
                """
                INSERT INTO users (name, email, password_hash, role, status)
                VALUES (%s, %s, %s, 'USER', 'ACTIVE')
                """,
                (name, email, password_hash),
            )
            session[CLIENT_SESSION_KEY] = result["lastrowid"]
            flash("Account created! Welcome to CherryStream.", "success")
            return redirect(url_for("client.home"))
        except Exception as exc:
            flash(format_db_error(exc), "danger")
            return render_template("client/register.html", name=name, email=email)

    return render_template("client/register.html", name="", email="")


@client_bp.route("/logout", methods=["POST"])
def logout():
    session.pop(CLIENT_SESSION_KEY, None)
    flash("You have been signed out.", "info")
    return redirect(url_for("client.login"))


# ---------- Home & Search ----------

@client_bp.route("/")
def home():
    if not session.get(CLIENT_SESSION_KEY):
        return render_template("client/landing.html")

    @client_required
    def _authenticated_home():
        user_id = g.current_client["user_id"]
        try:
            songs = _fetch_songs_for_client(user_id)
            playlists = query_all(
                """
                SELECT ps.playlist_id, ps.playlist_name, ps.song_count, ps.total_duration,
                       p.description, p.cover_path
                FROM playlist_summary ps
                JOIN playlist p ON p.playlist_id = ps.playlist_id
                WHERE ps.user_id = %s
                ORDER BY p.created_at DESC
                LIMIT 4
                """,
                (user_id,),
            )
            _enrich_playlists(playlists)
            recent_history = query_all(
                """
                SELECT h.history_id, h.played_at, h.play_duration, s.song_id, s.title, s.duration,
                       s.file_path, s.cover_path, al.cover_path AS album_cover_path,
                       COALESCE(al.album_name, 'Single') AS album_name
                FROM listening_history h
                JOIN song s ON s.song_id = h.song_id
                LEFT JOIN album al ON al.album_id = s.album_id
                WHERE h.user_id = %s
                ORDER BY h.played_at DESC, h.history_id DESC
                LIMIT 5
                """,
                (user_id,),
            )
            _enrich_songs(recent_history)
        except Exception as exc:
            flash(format_db_error(exc), "danger")
            songs, playlists, recent_history = [], [], []

        return render_template(
            "client/home.html",
            songs=songs,
            playlists=playlists,
            recent_history=recent_history,
        )

    return _authenticated_home()


@client_bp.route("/search")
@client_required
def search():
    user_id = g.current_client["user_id"]
    q = request.args.get("q", "").strip()
    genre_id = parse_optional_int(request.args.get("genre_id"))

    try:
        genres = query_all("SELECT genre_id, genre_name FROM genre ORDER BY genre_name")
        songs = _fetch_songs_for_client(user_id, search_q=q, genre_id=genre_id)
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        genres, songs = [], []

    return render_template(
        "client/search.html",
        songs=songs,
        genres=genres,
        q=q,
        selected_genre_id=genre_id,
    )


# ---------- Audio Streaming & Listening History ----------

@client_bp.route("/songs/<int:song_id>/audio")
@client_required
def stream_song(song_id):
    try:
        song = query_one(
            "SELECT song_id, title, file_path FROM song WHERE song_id = %s",
            (song_id,),
        )
    except Exception as exc:
        return jsonify({"error": format_db_error(exc)}), 503

    if not song:
        return jsonify({"error": "Song not found."}), 404

    response = send_audio_response(song["file_path"])
    if response is None:
        return (
            jsonify(
                {
                    "error": (
                        f"Audio file is not available for '{song['title']}' yet. "
                        "An administrator must upload audio for this track."
                    )
                }
            ),
            404,
        )
    return response


@client_bp.route("/covers/<entity>/<int:record_id>")
@client_required
def cover_image(entity, record_id):
    user_id = g.current_client["user_id"]
    cover_path = None

    try:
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
        elif entity == "playlist":
            row = query_one(
                "SELECT cover_path FROM playlist WHERE playlist_id = %s AND user_id = %s",
                (record_id, user_id),
            )
            if row:
                cover_path = row["cover_path"]
    except Exception:
        return ("", 404)

    response = send_cover_response(cover_path)
    if response is None:
        return ("", 404)
    return response


@client_bp.route("/history")
@client_required
def history():
    user_id = g.current_client["user_id"]
    try:
        entries = query_all(
            """
            SELECT h.history_id, h.played_at, h.play_duration,
                   s.song_id, s.title, s.duration, s.file_path,
                   s.cover_path, al.cover_path AS album_cover_path,
                   COALESCE(al.album_name, 'Single') AS album_name,
                   GROUP_CONCAT(DISTINCT ar.artist_name ORDER BY sa.role, ar.artist_name SEPARATOR ', ') AS artists
            FROM listening_history h
            JOIN song s ON s.song_id = h.song_id
            LEFT JOIN album al ON al.album_id = s.album_id
            LEFT JOIN song_artist sa ON sa.song_id = s.song_id
            LEFT JOIN artist ar ON ar.artist_id = sa.artist_id
            WHERE h.user_id = %s
            GROUP BY h.history_id, h.played_at, h.play_duration, s.song_id, s.title,
                     s.duration, s.file_path, s.cover_path, al.cover_path, al.album_name
            ORDER BY h.played_at DESC, h.history_id DESC
            LIMIT 100
            """,
            (user_id,),
        )
        _enrich_songs(entries)
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        entries = []

    return render_template("client/history.html", entries=entries)


@client_bp.route("/history/log", methods=["POST"])
@client_required
def log_play():
    user_id = g.current_client["user_id"]
    payload = request.get_json(silent=True) or request.form
    song_id = parse_positive_int(payload.get("song_id"))
    raw_duration = payload.get("play_duration", 0)
    try:
        play_duration = max(0, int(raw_duration))
    except (TypeError, ValueError):
        play_duration = 0

    if not song_id:
        return jsonify({"error": "Invalid song_id."}), 400

    try:
        res = execute_write(
            """
            INSERT INTO listening_history (user_id, song_id, play_duration)
            VALUES (%s, %s, %s)
            """,
            (user_id, song_id, play_duration),
        )
        return jsonify({"history_id": res["lastrowid"]}), 201
    except Exception as exc:
        return jsonify({"error": format_db_error(exc)}), 400


@client_bp.route("/history/log/<int:history_id>/progress", methods=["POST"])
@client_required
def update_play_progress(history_id):
    user_id = g.current_client["user_id"]
    payload = request.get_json(silent=True) or request.form
    try:
        play_duration = max(0, int(payload.get("play_duration", 0)))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid play_duration."}), 400

    try:
        res = execute_write(
            """
            UPDATE listening_history
            SET play_duration = GREATEST(play_duration, %s)
            WHERE history_id = %s AND user_id = %s
            """,
            (play_duration, history_id, user_id),
        )
        if res["rowcount"] == 0:
            return jsonify({"error": "History entry not found."}), 404
        return jsonify({"ok": True, "play_duration": play_duration})
    except Exception as exc:
        return jsonify({"error": format_db_error(exc)}), 400


# ---------- Favourites ----------

@client_bp.route("/favourites")
@client_required
def favourites():
    user_id = g.current_client["user_id"]
    try:
        songs = _fetch_songs_for_client(user_id, only_favourites=True)
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        songs = []
    return render_template("client/favourites.html", songs=songs)


@client_bp.route("/favourites/toggle/<int:song_id>", methods=["POST"])
@client_required
def toggle_favourite(song_id):
    user_id = g.current_client["user_id"]
    try:
        existing = query_one(
            "SELECT 1 AS ok FROM favourite WHERE user_id = %s AND song_id = %s",
            (user_id, song_id),
        )
        if existing:
            execute_write(
                "DELETE FROM favourite WHERE user_id = %s AND song_id = %s",
                (user_id, song_id),
            )
            is_fav = False
            msg = "Removed from favourites."
        else:
            execute_write(
                "INSERT INTO favourite (user_id, song_id) VALUES (%s, %s)",
                (user_id, song_id),
            )
            is_fav = True
            msg = "Added to favourites."

        if _wants_json():
            return jsonify({"ok": True, "is_favourite": is_fav, "message": msg})
        flash(msg, "success")
    except Exception as exc:
        err_msg = format_db_error(exc)
        if _wants_json():
            return jsonify({"error": err_msg}), 400
        flash(err_msg, "danger")

    return redirect(request.referrer or url_for("client.home"))


# ---------- Playlists ----------

@client_bp.route("/playlists")
@client_required
def playlists():
    user_id = g.current_client["user_id"]
    try:
        rows = query_all(
            """
            SELECT ps.playlist_id, ps.playlist_name, ps.user_id, ps.song_count, ps.total_duration,
                   p.description, p.created_at, p.cover_path
            FROM playlist_summary ps
            JOIN playlist p ON p.playlist_id = ps.playlist_id
            WHERE ps.user_id = %s
            ORDER BY p.created_at DESC
            """,
            (user_id,),
        )
        _enrich_playlists(rows)
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        rows = []
    return render_template("client/playlists.html", playlists=rows)


@client_bp.route("/playlists/create", methods=["POST"])
@client_required
def create_playlist():
    user_id = g.current_client["user_id"]
    name = request.form.get("playlist_name", "").strip()
    description = request.form.get("description", "").strip() or None
    uploaded_cover = request.files.get("cover_file")

    if not name or len(name) > 100:
        flash("Playlist name is required (1-100 characters).", "danger")
        return redirect(url_for("client.playlists"))

    if description and len(description) > 255:
        flash("Description must be 255 characters or fewer.", "danger")
        return redirect(url_for("client.playlists"))

    new_cover_path = None
    try:
        if uploaded_cover and uploaded_cover.filename:
            new_cover_path = save_uploaded_cover(uploaded_cover)

        res = execute_write(
            """
            INSERT INTO playlist (playlist_name, description, user_id, cover_path)
            VALUES (%s, %s, %s, %s)
            """,
            (name, description, user_id, new_cover_path),
        )
        flash(f"Playlist '{name}' created.", "success")
        return redirect(url_for("client.playlist_detail", playlist_id=res["lastrowid"]))
    except MediaUploadError as exc:
        if new_cover_path:
            delete_cover_file(new_cover_path)
        flash(str(exc), "danger")
        return redirect(url_for("client.playlists"))
    except Exception as exc:
        if new_cover_path:
            delete_cover_file(new_cover_path)
        flash(format_db_error(exc), "danger")
        return redirect(url_for("client.playlists"))


@client_bp.route("/playlists/<int:playlist_id>")
@client_required
def playlist_detail(playlist_id):
    user_id = g.current_client["user_id"]
    try:
        playlist = query_one(
            """
            SELECT ps.playlist_id, ps.playlist_name, ps.user_id, ps.song_count, ps.total_duration,
                   p.description, p.created_at, p.cover_path
            FROM playlist_summary ps
            JOIN playlist p ON p.playlist_id = ps.playlist_id
            WHERE ps.playlist_id = %s AND ps.user_id = %s
            """,
            (playlist_id, user_id),
        )
        if not playlist:
            flash("Playlist not found.", "warning")
            return redirect(url_for("client.playlists"))
        playlist["cover_exists"] = cover_file_exists(playlist["cover_path"])

        tracks = query_all(
            """
            SELECT ps.position, ps.added_at, s.song_id, s.title, s.duration, s.file_path,
                   s.cover_path, al.cover_path AS album_cover_path,
                   COALESCE(al.album_name, 'Single') AS album_name,
                   GROUP_CONCAT(DISTINCT ar.artist_name ORDER BY sa.role, ar.artist_name SEPARATOR ', ') AS artists,
                   MAX(CASE WHEN f.user_id IS NOT NULL THEN 1 ELSE 0 END) AS is_favourite
            FROM playlist_song ps
            JOIN song s ON s.song_id = ps.song_id
            LEFT JOIN album al ON al.album_id = s.album_id
            LEFT JOIN song_artist sa ON sa.song_id = s.song_id
            LEFT JOIN artist ar ON ar.artist_id = sa.artist_id
            LEFT JOIN favourite f ON f.song_id = s.song_id AND f.user_id = %s
            WHERE ps.playlist_id = %s
            GROUP BY ps.position, ps.added_at, s.song_id, s.title, s.duration, s.file_path,
                     s.cover_path, al.cover_path, al.album_name
            ORDER BY ps.position ASC
            """,
            (user_id, playlist_id),
        )
        _enrich_songs(tracks)

        available_songs = query_all(
            """
            SELECT s.song_id, s.title, s.duration,
                   GROUP_CONCAT(DISTINCT ar.artist_name ORDER BY sa.role, ar.artist_name SEPARATOR ', ') AS artists
            FROM song s
            LEFT JOIN song_artist sa ON sa.song_id = s.song_id
            LEFT JOIN artist ar ON ar.artist_id = sa.artist_id
            WHERE NOT EXISTS (
                SELECT 1 FROM playlist_song ps
                WHERE ps.playlist_id = %s AND ps.song_id = s.song_id
            )
            GROUP BY s.song_id, s.title, s.duration
            ORDER BY s.title
            """,
            (playlist_id,),
        )
    except Exception as exc:
        flash(format_db_error(exc), "danger")
        return redirect(url_for("client.playlists"))

    return render_template(
        "client/playlist_detail.html",
        playlist=playlist,
        tracks=tracks,
        available_songs=available_songs,
    )


@client_bp.route("/playlists/<int:playlist_id>/rename", methods=["POST"])
@client_required
def rename_playlist(playlist_id):
    user_id = g.current_client["user_id"]
    name = request.form.get("playlist_name", "").strip()
    description = request.form.get("description", "").strip() or None
    uploaded_cover = request.files.get("cover_file")

    if not name or len(name) > 100:
        flash("Playlist name is required (1-100 characters).", "danger")
        return redirect(url_for("client.playlist_detail", playlist_id=playlist_id))

    new_cover_path = None
    try:
        existing = query_one(
            "SELECT cover_path FROM playlist WHERE playlist_id = %s AND user_id = %s",
            (playlist_id, user_id),
        )
        if not existing:
            flash("Playlist not found.", "warning")
            return redirect(url_for("client.playlists"))
        old_cover_path = existing["cover_path"]

        if uploaded_cover and uploaded_cover.filename:
            new_cover_path = save_uploaded_cover(uploaded_cover)

        target_cover = new_cover_path or old_cover_path
        execute_write(
            """
            UPDATE playlist
            SET playlist_name = %s, description = %s, cover_path = %s
            WHERE playlist_id = %s AND user_id = %s
            """,
            (name, description, target_cover, playlist_id, user_id),
        )
        if new_cover_path and old_cover_path and new_cover_path != old_cover_path:
            delete_cover_file(old_cover_path)

        flash("Playlist updated.", "success")
    except MediaUploadError as exc:
        if new_cover_path:
            delete_cover_file(new_cover_path)
        flash(str(exc), "danger")
    except Exception as exc:
        if new_cover_path:
            delete_cover_file(new_cover_path)
        flash(format_db_error(exc), "danger")
    return redirect(url_for("client.playlist_detail", playlist_id=playlist_id))


@client_bp.route("/playlists/<int:playlist_id>/delete", methods=["POST"])
@client_required
def delete_playlist(playlist_id):
    user_id = g.current_client["user_id"]
    try:
        row = query_one(
            "SELECT cover_path FROM playlist WHERE playlist_id = %s AND user_id = %s",
            (playlist_id, user_id),
        )
        if not row:
            flash("Playlist not found.", "warning")
            return redirect(url_for("client.playlists"))

        execute_write(
            "DELETE FROM playlist WHERE playlist_id = %s AND user_id = %s",
            (playlist_id, user_id),
        )
        if row["cover_path"]:
            delete_cover_file(row["cover_path"])
        flash("Playlist deleted.", "success")
    except Exception as exc:
        flash(format_db_error(exc), "danger")
    return redirect(url_for("client.playlists"))


@client_bp.route("/playlists/add-track", methods=["POST"])
@client_required
def add_track_to_playlist():
    user_id = g.current_client["user_id"]
    payload = request.get_json(silent=True) or request.form
    playlist_id = parse_positive_int(payload.get("playlist_id"))
    playlist_name_input = str(payload.get("playlist_name", "") or "").strip()
    song_id = parse_positive_int(payload.get("song_id"))

    if not song_id:
        msg = "Select a valid song."
        if _wants_json():
            return jsonify({"error": msg}), 400
        flash(msg, "danger")
        return redirect(request.referrer or url_for("client.playlists"))

    if not playlist_id and not playlist_name_input:
        msg = "Choose an existing playlist or enter a playlist name."
        if _wants_json():
            return jsonify({"error": msg}), 400
        flash(msg, "danger")
        return redirect(request.referrer or url_for("client.playlists"))

    if playlist_name_input and len(playlist_name_input) > 100:
        msg = "Playlist name must be 100 characters or fewer."
        if _wants_json():
            return jsonify({"error": msg}), 400
        flash(msg, "danger")
        return redirect(request.referrer or url_for("client.playlists"))

    try:
        target_name = None
        with transaction() as (_, cursor):
            if playlist_name_input:
                cursor.execute(
                    """
                    SELECT playlist_id, playlist_name
                    FROM playlist
                    WHERE user_id = %s AND playlist_name = %s
                    FOR UPDATE
                    """,
                    (user_id, playlist_name_input),
                )
                existing_pl = cursor.fetchone()
                if existing_pl:
                    playlist_id = existing_pl["playlist_id"]
                    target_name = existing_pl["playlist_name"]
                else:
                    cursor.execute(
                        """
                        INSERT INTO playlist (playlist_name, user_id)
                        VALUES (%s, %s)
                        """,
                        (playlist_name_input, user_id),
                    )
                    playlist_id = cursor.lastrowid
                    target_name = playlist_name_input
            else:
                cursor.execute(
                    "SELECT playlist_id, playlist_name FROM playlist WHERE playlist_id = %s AND user_id = %s",
                    (playlist_id, user_id),
                )
                owner = cursor.fetchone()
                if not owner:
                    msg = "Playlist not found or access denied."
                    if _wants_json():
                        return jsonify({"error": msg}), 404
                    flash(msg, "danger")
                    return redirect(url_for("client.playlists"))
                target_name = owner["playlist_name"]

            cursor.execute("CALL add_to_playlist(%s, %s)", (playlist_id, song_id))

        msg = f"Track added to '{target_name}'."
        if _wants_json():
            return jsonify({"ok": True, "message": msg, "playlist_id": playlist_id})
        flash(msg, "success")
    except Exception as exc:
        err_msg = format_db_error(exc)
        if "duplicate" in err_msg.lower():
            err_msg = "This song is already in the selected playlist."
        if _wants_json():
            return jsonify({"error": err_msg}), 400
        flash(err_msg, "danger")

    return redirect(request.referrer or url_for("client.playlist_detail", playlist_id=playlist_id))


@client_bp.route("/playlists/<int:playlist_id>/remove-track/<int:song_id>", methods=["POST"])
@client_required
def remove_track_from_playlist(playlist_id, song_id):
    user_id = g.current_client["user_id"]
    try:
        with transaction() as (_, cursor):
            cursor.execute(
                "SELECT playlist_id FROM playlist WHERE playlist_id = %s AND user_id = %s FOR UPDATE",
                (playlist_id, user_id),
            )
            if not cursor.fetchone():
                flash("Playlist not found.", "warning")
                return redirect(url_for("client.playlists"))

            cursor.execute(
                "DELETE FROM playlist_song WHERE playlist_id = %s AND song_id = %s",
                (playlist_id, song_id),
            )
            if cursor.rowcount == 0:
                flash("Track was not in this playlist.", "warning")
                return redirect(url_for("client.playlist_detail", playlist_id=playlist_id))

            cursor.execute(
                "SELECT song_id FROM playlist_song WHERE playlist_id = %s ORDER BY position ASC FOR UPDATE",
                (playlist_id,),
            )
            remaining_ids = [row["song_id"] for row in cursor.fetchall()]
            _reorder_playlist_positions(cursor, playlist_id, remaining_ids)

        flash("Track removed from playlist.", "success")
    except Exception as exc:
        flash(format_db_error(exc), "danger")
    return redirect(url_for("client.playlist_detail", playlist_id=playlist_id))


@client_bp.route("/playlists/<int:playlist_id>/reorder", methods=["POST"])
@client_required
def reorder_playlist(playlist_id):
    user_id = g.current_client["user_id"]

    try:
        with transaction() as (_, cursor):
            cursor.execute(
                "SELECT playlist_id FROM playlist WHERE playlist_id = %s AND user_id = %s FOR UPDATE",
                (playlist_id, user_id),
            )
            if not cursor.fetchone():
                if _wants_json():
                    return jsonify({"error": "Playlist not found."}), 404
                flash("Playlist not found.", "warning")
                return redirect(url_for("client.playlists"))

            cursor.execute(
                """
                SELECT song_id, position
                FROM playlist_song
                WHERE playlist_id = %s
                ORDER BY position ASC
                FOR UPDATE
                """,
                (playlist_id,),
            )
            current_rows = cursor.fetchall()
            current_ids = [row["song_id"] for row in current_rows]

            if request.is_json:
                raw_ids = (request.get_json(silent=True) or {}).get("song_ids", [])
                new_order = [parse_positive_int(x) for x in raw_ids]
                if (
                    len(new_order) != len(current_ids)
                    or any(x is None for x in new_order)
                    or set(new_order) != set(current_ids)
                    or len(set(new_order)) != len(new_order)
                ):
                    return jsonify({"error": "Invalid track order list."}), 400
            else:
                move_song_id = parse_positive_int(request.form.get("song_id"))
                direction = request.form.get("direction", "")
                if move_song_id not in current_ids or direction not in ("up", "down"):
                    flash("Invalid track move request.", "danger")
                    return redirect(url_for("client.playlist_detail", playlist_id=playlist_id))

                idx = current_ids.index(move_song_id)
                new_order = list(current_ids)
                if direction == "up" and idx > 0:
                    new_order[idx - 1], new_order[idx] = new_order[idx], new_order[idx - 1]
                elif direction == "down" and idx < len(new_order) - 1:
                    new_order[idx + 1], new_order[idx] = new_order[idx], new_order[idx + 1]

            _reorder_playlist_positions(cursor, playlist_id, new_order)

        if _wants_json():
            return jsonify({"ok": True, "order": new_order})
        flash("Track order updated.", "success")
    except Exception as exc:
        err_msg = format_db_error(exc)
        if _wants_json():
            return jsonify({"error": err_msg}), 400
        flash(err_msg, "danger")

    return redirect(url_for("client.playlist_detail", playlist_id=playlist_id))
