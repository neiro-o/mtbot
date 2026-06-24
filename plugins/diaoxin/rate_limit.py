import hashlib
import math
from pathlib import Path
import time
from datetime import date


INTERVAL_SECONDS = 30
CACHE_DIR = Path(__file__).resolve().parent / "data" / "image_rate_limit"
DAILY_CACHE_DIR = Path(__file__).resolve().parent / "data" / "daily_query_rate_limit"

FIRST_QUERY = "first_query"
UPLOAD_REQUIRED = "upload_required"
QUERY_ALLOWED = "query_allowed"


def check_image_parse_rate_limit(sender_id: str) -> int:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / f"{hashlib.sha256(sender_id.encode()).hexdigest()}.txt"
    try:
        previous = float(path.read_text().strip())
    except (FileNotFoundError, ValueError):
        previous = 0
    remaining = INTERVAL_SECONDS - (time.time() - previous)
    if remaining > 0:
        return max(1, math.ceil(remaining))
    path.write_text(str(time.time()))
    return 0


def _daily_path(sender_id: str, record_type: str) -> Path:
    digest = hashlib.sha256(sender_id.encode()).hexdigest()
    return DAILY_CACHE_DIR / f"{digest}.{record_type}.txt"


def _is_today(path: Path) -> bool:
    try:
        return path.read_text().strip() == date.today().isoformat()
    except FileNotFoundError:
        return False


def check_daily_query_limit(sender_id: str) -> str:
    """Consume the free daily query or check whether today's upload unlocks queries."""
    DAILY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if _is_today(_daily_path(sender_id, "upload")):
        return QUERY_ALLOWED

    query_path = _daily_path(sender_id, "query")
    if _is_today(query_path):
        return UPLOAD_REQUIRED

    query_path.write_text(date.today().isoformat())
    return FIRST_QUERY


def has_daily_upload(sender_id: str) -> bool:
    """Return whether the sender successfully uploaded a share link today."""
    return _is_today(_daily_path(sender_id, "upload"))


def record_daily_upload(sender_id: str) -> None:
    DAILY_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _daily_path(sender_id, "upload").write_text(date.today().isoformat())
