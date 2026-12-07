"""Audio and cover image upload validation, sanitised storage, and safe serving."""

from pathlib import Path
import uuid
from flask import current_app, send_from_directory
from werkzeug.utils import secure_filename
from music_app.config import BASE_DIR


class MediaUploadError(ValueError):
    """Raised when an uploaded audio or cover image file fails validation."""


# Backwards-compatible alias for audio upload errors
AudioUploadError = MediaUploadError


def get_upload_root():
    return Path(current_app.config["UPLOAD_FOLDER"]).resolve()


def get_sample_media_root():
    return (BASE_DIR / "sample_media").resolve()


def normalize_relative_path(file_path):
    """Return a clean POSIX relative path or None if unsafe/empty."""
    if not file_path:
        return None
    cleaned = file_path.replace("\\", "/").lstrip("/")
    rel = Path(cleaned)
    if rel.is_absolute() or ".." in rel.parts:
        return None
    return rel.as_posix()


def _resolve_in_root(root, rel_posix):
    candidate = (root / rel_posix).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate


def _find_media_root_and_path(file_path):
    """Locate an existing media file in UPLOAD_FOLDER first, then sample_media."""
    rel_posix = normalize_relative_path(file_path)
    if not rel_posix:
        return None, None, None
    for root in (get_upload_root(), get_sample_media_root()):
        candidate = _resolve_in_root(root, rel_posix)
        if candidate and candidate.is_file():
            return root, candidate, rel_posix
    return None, None, None


def resolve_media_path(file_path):
    """Resolve a DB relative path in UPLOAD_FOLDER or sample_media, or None if invalid/missing."""
    _, candidate, _ = _find_media_root_and_path(file_path)
    if candidate:
        return candidate
    rel_posix = normalize_relative_path(file_path)
    if not rel_posix:
        return None
    return _resolve_in_root(get_upload_root(), rel_posix)


def media_file_exists(file_path):
    """Return True if the relative file_path exists in uploads or sample_media."""
    _, candidate, _ = _find_media_root_and_path(file_path)
    return bool(candidate)


def _save_uploaded_media(
    file_storage,
    *,
    subdir,
    allowed_exts,
    allowed_mimes,
    mime_prefix,
    max_bytes,
    max_mb_label,
    kind_label,
):
    """Validate and save an uploaded file under UPLOAD_FOLDER/<subdir>/."""
    if not file_storage or not file_storage.filename:
        raise MediaUploadError(f"Please choose a {kind_label} file to upload.")

    original_name = secure_filename(file_storage.filename)
    if not original_name or "." not in original_name:
        raise MediaUploadError(f"Invalid filename. Please upload a valid {kind_label} file.")

    ext = original_name.rsplit(".", 1)[1].lower()
    if ext not in allowed_exts:
        allowed_list = ", ".join(sorted(allowed_exts))
        raise MediaUploadError(
            f"Unsupported {kind_label} type '.{ext}'. Allowed formats: {allowed_list}."
        )

    mimetype = (file_storage.mimetype or "").lower().split(";")[0].strip()
    if (
        mimetype
        and mimetype != "application/octet-stream"
        and not mimetype.startswith(mime_prefix)
        and mimetype not in allowed_mimes
    ):
        raise MediaUploadError(
            f"Unsupported content type '{mimetype}'. Only {kind_label} files are allowed."
        )

    file_storage.stream.seek(0, 2)
    size_bytes = file_storage.stream.tell()
    file_storage.stream.seek(0)
    if size_bytes == 0:
        raise MediaUploadError(f"The uploaded {kind_label} file is empty.")

    if size_bytes > max_bytes:
        raise MediaUploadError(
            f"{kind_label.capitalize()} file exceeds the {max_mb_label} MB upload limit."
        )

    target_dir = get_upload_root() / subdir
    target_dir.mkdir(parents=True, exist_ok=True)

    unique_name = f"{uuid.uuid4().hex[:10]}_{original_name}"
    target_path = target_dir / unique_name
    file_storage.save(target_path)

    return f"{subdir}/{unique_name}"


def save_uploaded_audio(file_storage):
    """Validate and save an uploaded audio file, returning its relative DB file_path."""
    max_mb = current_app.config.get("MAX_UPLOAD_MB", 25)
    return _save_uploaded_media(
        file_storage,
        subdir=current_app.config["SONGS_SUBDIR"],
        allowed_exts=current_app.config["ALLOWED_AUDIO_EXTENSIONS"],
        allowed_mimes=current_app.config["ALLOWED_AUDIO_MIMETYPES"],
        mime_prefix="audio/",
        max_bytes=current_app.config.get("MAX_CONTENT_LENGTH", max_mb * 1024 * 1024),
        max_mb_label=max_mb,
        kind_label="audio",
    )


def save_uploaded_cover(file_storage):
    """Validate and save an uploaded cover image, returning its relative DB cover_path."""
    max_mb = current_app.config.get("MAX_IMAGE_UPLOAD_MB", 5)
    return _save_uploaded_media(
        file_storage,
        subdir=current_app.config.get("COVERS_SUBDIR", "covers"),
        allowed_exts=current_app.config.get(
            "ALLOWED_IMAGE_EXTENSIONS", {"jpg", "jpeg", "png", "webp"}
        ),
        allowed_mimes=current_app.config.get(
            "ALLOWED_IMAGE_MIMETYPES", {"image/jpeg", "image/png", "image/webp"}
        ),
        mime_prefix="image/",
        max_bytes=max_mb * 1024 * 1024,
        max_mb_label=max_mb,
        kind_label="image",
    )


def delete_media_file(file_path):
    """Delete an uploaded file on disk if it exists inside UPLOAD_FOLDER (never deletes sample_media)."""
    rel_posix = normalize_relative_path(file_path)
    if not rel_posix:
        return
    candidate = _resolve_in_root(get_upload_root(), rel_posix)
    if candidate and candidate.is_file():
        try:
            candidate.unlink()
        except OSError:
            pass


def send_media_response(file_path):
    """Serve a file from UPLOAD_FOLDER or sample_media with HTTP Range support, or None if missing."""
    root, candidate, rel_posix = _find_media_root_and_path(file_path)
    if not root or not candidate or not rel_posix:
        return None
    return send_from_directory(
        str(root),
        rel_posix,
        conditional=True,
    )


# Backwards-compatible aliases
audio_file_exists = media_file_exists
delete_audio_file = delete_media_file
send_audio_response = send_media_response
cover_file_exists = media_file_exists
delete_cover_file = delete_media_file
send_cover_response = send_media_response
