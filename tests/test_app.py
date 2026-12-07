"""Automated tests for auth, CSRF, role isolation, error mapping, audio uploads, and playlist ordering."""

import io
from unittest.mock import MagicMock, patch
import pymysql
import pytest
from werkzeug.datastructures import FileStorage
from werkzeug.security import generate_password_hash

from music_app import create_app
from music_app.config import Config
from music_app.db import DatabaseConfigError, format_db_error
from music_app.media import (
    AudioUploadError,
    MediaUploadError,
    audio_file_exists,
    cover_file_exists,
    delete_audio_file,
    delete_cover_file,
    save_uploaded_audio,
    save_uploaded_cover,
)
from music_app.routes.client import _reorder_playlist_positions
from scripts.prepare_cloud_sql import clean_dump_for_cloud


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = Config.SECRET_KEY or "test-secret-key-for-pytest"


@pytest.fixture()
def app():
    return create_app(TestConfig)


@pytest.fixture()
def client(app):
    return app.test_client()


def test_error_formatting():
    dup_email = pymysql.err.IntegrityError(1062, "Duplicate entry 'a@b.com' for key 'email'")
    assert "email" in format_db_error(dup_email).lower()

    dup_genre = pymysql.err.IntegrityError(1062, "Duplicate entry 'Pop' for key 'genre_name'")
    assert "genre" in format_db_error(dup_genre).lower()

    fk_parent = pymysql.err.IntegrityError(1451, "Cannot delete or update a parent row")
    assert "reference" in format_db_error(fk_parent).lower()

    fk_child = pymysql.err.IntegrityError(1452, "Cannot add or update a child row")
    assert "does not exist" in format_db_error(fk_child).lower()

    trigger_err = pymysql.err.DatabaseError(1644, "Admin cannot be demoted or blocked")
    assert format_db_error(trigger_err) == "Admin cannot be demoted or blocked"

    auth_err = pymysql.err.OperationalError(1045, "Access denied")
    assert "authentication failed" in format_db_error(auth_err).lower()

    cfg_err = DatabaseConfigError("Please replace DB_PASSWORD")
    assert "DB_PASSWORD" in format_db_error(cfg_err)


def test_csrf_blocks_missing_token(client):
    resp = client.post("/login", data={"email": "a@example.com", "password": "password123"})
    assert resp.status_code == 302
    assert "/login" in resp.headers["Location"]

    json_resp = client.post(
        "/history/log",
        json={"song_id": 1},
        headers={"Accept": "application/json"},
    )
    assert json_resp.status_code == 400


def test_landing_page_and_protected_redirect(client):
    landing = client.get("/")
    assert landing.status_code == 200
    body = landing.get_data(as_text=True)
    assert "/login" in body
    assert "/register" in body
    assert "/admin/login" in body

    protected = client.get("/playlists")
    assert protected.status_code == 302
    assert "/login" in protected.headers["Location"]


def test_role_and_status_isolation(client):
    active_user = {
        "user_id": 2,
        "name": "Asha",
        "email": "asha@example.com",
        "password_hash": generate_password_hash("password123"),
        "role": "USER",
        "status": "ACTIVE",
        "created_at": None,
    }
    blocked_user = dict(active_user, status="BLOCKED")
    admin_user = {
        "user_id": 1,
        "name": "Admin",
        "email": "admin@musicapp.com",
        "password_hash": generate_password_hash("adminpass123"),
        "role": "ADMIN",
        "status": "ACTIVE",
        "created_at": None,
    }

    with client.session_transaction() as sess:
        sess["_csrf_token"] = "tok123"
        sess["client_user_id"] = 2

    with patch("music_app.auth.query_one", return_value=active_user), \
         patch("music_app.routes.client.query_all", return_value=[]):
        assert client.get("/").status_code == 200
        adm_resp = client.get("/admin/")
        assert adm_resp.status_code == 302
        assert "/admin/login" in adm_resp.headers["Location"]

    with patch("music_app.auth.query_one", return_value=blocked_user):
        blk_resp = client.get("/")
        assert blk_resp.status_code == 302
        assert "/login" in blk_resp.headers["Location"]

    with client.session_transaction() as sess:
        sess.clear()
        sess["_csrf_token"] = "tok123"
        sess["admin_user_id"] = 1

    with patch("music_app.auth.query_one", return_value=admin_user), \
         patch("music_app.routes.admin.query_one", return_value={
             "song_count": 0, "album_count": 0, "artist_count": 0,
             "genre_count": 0, "active_users": 0, "blocked_users": 0,
             "playlist_count": 0, "play_count": 0,
         }), \
         patch("music_app.routes.admin.query_all", return_value=[]):
        assert client.get("/admin/").status_code == 200
        cli_protected = client.get("/playlists")
        assert cli_protected.status_code == 302
        assert "/login" in cli_protected.headers["Location"]
        cli_landing = client.get("/")
        assert cli_landing.status_code == 200
        assert "Listener App" in cli_landing.get_data(as_text=True)


def test_audio_upload_validation(app):
    with app.app_context():
        bad_ext = FileStorage(
            stream=io.BytesIO(b"not audio"),
            filename="script.exe",
            content_type="application/x-msdownload",
        )
        with pytest.raises(AudioUploadError):
            save_uploaded_audio(bad_ext)

        bad_mime = FileStorage(
            stream=io.BytesIO(b"<script>alert(1)</script>"),
            filename="fake.mp3",
            content_type="text/html",
        )
        with pytest.raises(AudioUploadError):
            save_uploaded_audio(bad_mime)

        empty = FileStorage(
            stream=io.BytesIO(b""),
            filename="empty.mp3",
            content_type="audio/mpeg",
        )
        with pytest.raises(AudioUploadError):
            save_uploaded_audio(empty)

        good = FileStorage(
            stream=io.BytesIO(b"ID3\x03\x00\x00\x00\x00\x00\x00sample"),
            filename="../../Test Song (Demo).mp3",
            content_type="audio/mpeg",
        )
        rel = save_uploaded_audio(good)
        assert rel.startswith("songs/")
        assert ".." not in rel
        assert audio_file_exists(rel)
        delete_audio_file(rel)
        assert not audio_file_exists(rel)


def test_cover_image_upload_validation(app):
    with app.app_context():
        bad_svg = FileStorage(
            stream=io.BytesIO(b"<svg></svg>"),
            filename="evil.svg",
            content_type="image/svg+xml",
        )
        with pytest.raises(MediaUploadError):
            save_uploaded_cover(bad_svg)

        bad_mp3 = FileStorage(
            stream=io.BytesIO(b"ID3"),
            filename="song.mp3",
            content_type="audio/mpeg",
        )
        with pytest.raises(MediaUploadError):
            save_uploaded_cover(bad_mp3)

        good_png = FileStorage(
            stream=io.BytesIO(b"\x89PNG\r\n\x1a\nfake"),
            filename="Cover Art (1).png",
            content_type="image/png",
        )
        rel = save_uploaded_cover(good_png)
        assert rel.startswith("covers/")
        assert cover_file_exists(rel)
        delete_cover_file(rel)
        assert not cover_file_exists(rel)


def test_sample_media_fallback_and_delete_protection(app, tmp_path):
    app.config["UPLOAD_FOLDER"] = str(tmp_path)
    with app.app_context():
        sample_rel = "songs/629c060da3_danyvin-indie-pop-music-631888.mp3"
        assert audio_file_exists(sample_rel)
        # delete_audio_file only deletes from UPLOAD_FOLDER, leaving sample_media intact
        delete_audio_file(sample_rel)
        assert audio_file_exists(sample_rel)


def test_reorder_two_phase_shift_respects_unique_position():
    cursor = MagicMock()
    cursor.fetchall.return_value = [
        {"song_id": 10, "position": 1},
        {"song_id": 20, "position": 2},
        {"song_id": 30, "position": 3},
    ]

    _reorder_playlist_positions(cursor, 5, [30, 10, 20])

    executed_sqls = [call.args[0] for call in cursor.execute.call_args_list]
    executed_params = [call.args[1] for call in cursor.execute.call_args_list]

    assert "FOR UPDATE" in executed_sqls[0]
    assert "ORDER BY position DESC" in executed_sqls[1]
    shift_offset = executed_params[1][0]
    assert shift_offset > 3
    assert executed_params[2] == (1, 5, 30)
    assert executed_params[3] == (2, 5, 10)
    assert executed_params[4] == (3, 5, 20)


def test_client_missing_audio_returns_404_json(client):
    active_user = {
        "user_id": 2,
        "name": "Asha",
        "email": "asha@example.com",
        "role": "USER",
        "status": "ACTIVE",
        "created_at": None,
    }
    with client.session_transaction() as sess:
        sess["_csrf_token"] = "tok123"
        sess["client_user_id"] = 2

    with patch("music_app.auth.query_one", return_value=active_user), \
         patch("music_app.routes.client.query_one", return_value={
             "song_id": 1, "title": "Sunrise", "file_path": "songs/missing_sample.mp3"
         }):
        resp = client.get("/songs/1/audio")
        assert resp.status_code == 404
        assert "not available" in resp.get_json()["error"].lower()


def test_playlist_ownership_and_stored_procedure(client):
    user_a = {
        "user_id": 2,
        "name": "Asha",
        "email": "asha@example.com",
        "role": "USER",
        "status": "ACTIVE",
        "created_at": None,
    }
    with client.session_transaction() as sess:
        sess["_csrf_token"] = "tok123"
        sess["client_user_id"] = 2

    with patch("music_app.auth.query_one", return_value=user_a), \
         patch("music_app.routes.client.query_one", return_value=None):
        resp = client.get("/playlists/999")
        assert resp.status_code == 302
        assert "/playlists" in resp.headers["Location"]

    mock_cursor = MagicMock()
    mock_cursor.fetchone.return_value = {"playlist_id": 1, "playlist_name": "Morning"}
    mock_conn = MagicMock()
    with patch("music_app.auth.query_one", return_value=user_a), \
         patch("music_app.routes.client.transaction") as mock_tx:
        mock_tx.return_value.__enter__.return_value = (mock_conn, mock_cursor)
        resp = client.post(
            "/playlists/add-track",
            json={"playlist_id": 1, "song_id": 4},
            headers={"X-CSRFToken": "tok123", "Accept": "application/json"},
        )
        assert resp.status_code == 200
        assert mock_cursor.execute.call_args_list[-1].args == ("CALL add_to_playlist(%s, %s)", (1, 4))

    mock_cursor_new = MagicMock()
    mock_cursor_new.fetchone.return_value = None
    mock_cursor_new.lastrowid = 12
    with patch("music_app.auth.query_one", return_value=user_a), \
         patch("music_app.routes.client.transaction") as mock_tx:
        mock_tx.return_value.__enter__.return_value = (mock_conn, mock_cursor_new)
        resp = client.post(
            "/playlists/add-track",
            json={"playlist_name": "Chill Mix", "song_id": 4},
            headers={"X-CSRFToken": "tok123", "Accept": "application/json"},
        )
        assert resp.status_code == 200
        assert mock_cursor_new.execute.call_args_list[1].args[1] == ("Chill Mix", 2)
        assert mock_cursor_new.execute.call_args_list[2].args == ("CALL add_to_playlist(%s, %s)", (12, 4))


def test_clean_dump_for_cloud():
    raw = """
    CREATE TABLE playlist (
      CONSTRAINT `1` FOREIGN KEY (user_id) REFERENCES users (user_id)
    );
    /*!50003 CREATE*/ /*!50017 DEFINER=`root`@`localhost`*/ /*!50003 TRIGGER trg_playlist_position BEFORE INSERT ON playlist_song
    FOR EACH ROW BEGIN SET NEW.position = 1; END */;;
    CREATE DEFINER=`root`@`localhost` PROCEDURE `add_to_playlist`(IN p_playlist INT, IN p_song INT)
    BEGIN
      INSERT INTO playlist_song(playlist_id,song_id) VALUES (p_playlist,p_song);
    END ;;
    /*!50013 DEFINER=`root`@`localhost` SQL SECURITY DEFINER */
    CREATE ALGORITHM=UNDEFINED DEFINER=`root`@`localhost` SQL SECURITY DEFINER VIEW `playlist_summary` AS SELECT 1;
    """
    cleaned = clean_dump_for_cloud(raw)
    assert "CONSTRAINT `1`" not in cleaned
    assert "FOREIGN KEY (user_id)" in cleaned
    assert "DEFINER=" not in cleaned
    assert "TRIGGER" not in cleaned
    assert "SQL SECURITY INVOKER" in cleaned
    assert "COALESCE(MAX(position), 0) + 1" in cleaned

    kept = clean_dump_for_cloud(raw, keep_triggers=True)
    assert "CONSTRAINT `1`" not in kept
    assert "DEFINER=" not in kept
    assert "TRIGGER trg_playlist_position" in kept
    assert "SQL SECURITY INVOKER" in kept
