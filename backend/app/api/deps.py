import hmac

from fastapi import Header, HTTPException, Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from ..config import get_settings


def require_api_key(x_api_key: str | None = Header(default=None)) -> str:
    expected = get_settings().api_key.get_secret_value()
    if not x_api_key or not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="missing or invalid X-API-Key")
    return x_api_key


def rate_key(request: Request) -> str:
    """Limit per API key (falls back to client IP)."""
    return request.headers.get("x-api-key") or get_remote_address(request)


limiter = Limiter(key_func=rate_key, default_limits=["120/minute"], storage_uri=get_settings().redis_url,
                  headers_enabled=False)
