import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.config import get_settings

_WINDOW = 15 * 60
_AUTH_LIMIT = 20
_hits: dict[str, deque[float]] = defaultdict(deque)


def enforce_auth_rate_limit(request: Request) -> None:
    if get_settings().secret_key.startswith("test-"):
        return
    ip = request.client.host if request.client else "unknown"
    key = f"{ip}:{request.url.path}"
    now = time.monotonic()
    bucket = _hits[key]
    while bucket and now - bucket[0] > _WINDOW:
        bucket.popleft()
    if len(bucket) >= _AUTH_LIMIT:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again later.")
    bucket.append(now)
