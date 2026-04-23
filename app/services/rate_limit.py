import time
from functools import wraps

from flask import jsonify, request

from app.extensions import cache


def _client_ip():
    forwarded_for = request.headers.get("X-Forwarded-For", "")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _bucket_key(scope):
    if scope == "user":
        identity = request.headers.get("Authorization") or _client_ip()
    else:
        identity = _client_ip()
    return f"rate-limit:{request.endpoint}:{scope}:{identity}"


def rate_limit(limit, window_seconds, scope="ip"):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            key = _bucket_key(scope)
            now = int(time.time())
            bucket = cache.get(key) or {"count": 0, "reset_at": now + window_seconds}

            if bucket["reset_at"] <= now:
                bucket = {"count": 0, "reset_at": now + window_seconds}

            if bucket["count"] >= limit:
                retry_after = max(1, bucket["reset_at"] - now)
                response = jsonify({
                    "error": "Too many requests",
                    "details": f"Rate limit exceeded. Try again in {retry_after} seconds.",
                })
                response.status_code = 429
                response.headers["Retry-After"] = str(retry_after)
                return response

            bucket["count"] += 1
            cache.set(key, bucket, timeout=window_seconds)
            return view(*args, **kwargs)

        return wrapped

    return decorator
