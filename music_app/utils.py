"""Shared formatting and input parsing helpers."""

from urllib.parse import urlparse


def format_duration(seconds):
    """Format an integer number of seconds as M:SS or H:MM:SS."""
    if seconds is None:
        return "0:00"
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def parse_positive_int(raw_value):
    """Return a positive int or None if invalid/non-positive."""
    try:
        val = int(str(raw_value).strip())
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def parse_optional_int(raw_value):
    """Return an int or None when empty."""
    if raw_value is None or str(raw_value).strip() == "":
        return None
    try:
        return int(str(raw_value).strip())
    except (TypeError, ValueError):
        return None


def normalize_http_url(raw_url):
    """Validate and normalize an http(s) URL, returning None if invalid."""
    text = (raw_url or "").strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return text
