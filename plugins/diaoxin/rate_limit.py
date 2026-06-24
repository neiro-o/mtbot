import hashlib
import math
from pathlib import Path
import time


INTERVAL_SECONDS = 30
CACHE_DIR = Path(__file__).resolve().parent / "data" / "image_rate_limit"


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

