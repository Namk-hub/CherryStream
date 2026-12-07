"""Audio upload validation, sanitised storage, and safe streaming helpers."""

from pathlib import Path
import uuid
from flask import current_app, send_from_directory
from werkzeug.utils import secure_filename


class AudioUploadError(ValueError):
    """Raised when an uploaded audio file fails validation."""


def get_upload_root():
    return Path(current_app.config["UPLOAD_FOLDER"]).resolve()


def normalize_relative_audio_path(file_path):
    """Return a clean POSIX relative path or None if unsafe/empty."""
    if not file_path:
        return None
    cleaned = file_path.replace("\\", "/").lstrip("/")
    rel = Path(cleaned)
    if rel.is_absolute() or ".." in rel.parts:
        return None
    return rel.as_posix()


def resolve_audio_path(file_path):
    """Resolve a DB file_path safely inside UPLOAD_FOLDER, or return None if invalid."""
    rel_posix = normalize_relative_audio_path(file_path)
    if not rel_posix:
        return None
    root = get_upload_root()
    candidate = (root / rel_posix).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def audio_file_exists(file_path):
    """Return True if the song's file_path exists as a regular file on disk."""
    candidate = resolve_audio_path(file_path)
    return bool(candidate and candidate.is_file())


def save_uploaded_audio(file_storage):
    """Validate and save an uploaded audio file, returning its relative DB file_path."""
    if not file_storage or not file_storage.filename:
        raise AudioUploadError("Please choose an audio file to upload.")

    original_name = secure_filename(file_storage.filename)
    if not original_name or "." not in original_name:
        raise AudioUploadError("Invalid filename. Please upload a valid audio file.")

    ext = original_name.rsplit(".", 1)[1].lower()
    allowed_exts = current_app.config["ALLOWED_AUDIO_EXTENSIONS"]
    if ext not in allowed_exts:
        allowed_list = ", ".join(sorted(allowed_exts))
        raise AudioUploadError(
            f"Unsupported file type '.{ext}'. Allowed audio formats: {allowed_list}."
        )

    mimetype = (file_storage.mimetype or "").lower().split(";")[0].strip()
    allowed_mimes = current_app.config["ALLOWED_AUDIO_MIMETYPES"]
    if mimetype and mimetype != "application/octet-stream" and not mimetype.startswith("audio/") and mimetype not in allowed_mimes:
        raise AudioUploadError(
            f"Unsupported file content type '{mimetype}'. Only audio files are allowed."
        )

    # Check non-empty file stream
    file_storage.stream.seek(0, 2)
    size_bytes = file_storage.stream.tell()
    file_storage.stream.seek(0)
    if size_bytes == 0:
        raise AudioUploadError("The uploaded audio file is empty.")

    max_bytes = current_app.config.get("MAX_CONTENT_LENGTH", 25 * 1024 * 1024)
    if size_bytes > max_bytes:
        max_mb = current_app.config.get("MAX_UPLOAD_MB", 25)
        raise AudioUploadError(f"Audio file exceeds the {max_mb} MB upload limit.")

    songs_subdir = current_app.config["SONGS_SUBDIR"]
    target_dir = get_upload_root() / songs_subdir
    target_dir.mkdir(parents=True, exist_ok=True)

    unique_name = f"{uuid.uuid4().hex[:10]}_{original_name}"
    target_path = target_dir / unique_name
    file_storage.save(target_path)

    return f"{songs_subdir}/{unique_name}"


def delete_audio_file(file_path):
    """Delete an audio file on disk if it exists inside UPLOAD_FOLDER."""
    candidate = resolve_audio_path(file_path)
    if candidate and candidate.is_file():
        try:
            candidate.unlink()
        except OSError:
            pass


def send_audio_response(file_path):
    """Serve an audio file with HTTP Range support, or None if missing."""
    rel_posix = normalize_relative_audio_path(file_path)
    if not rel_posix:
        return None
    candidate = resolve_audio_path(rel_posix)
    if not candidate or not candidate.is_file():
        return None
    return send_from_directory(
        str(get_upload_root()),
        rel_posix,
        conditional=True,
    )
