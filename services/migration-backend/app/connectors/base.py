"""Shared HTTP handling for cloud connectors: maps provider failures onto the copier's two error types."""
import httpx

from ..cloudcopy import ProviderError, QuotaExceeded

QUOTA_REASONS = ("userratelimitexceeded", "ratelimitexceeded", "dailylimitexceeded", "quotaexceeded",
                 "storagequotaexceeded", "activitylimitreached", "throttled")


def retry_after(r: httpx.Response, default: int = 3600) -> int:
    try:
        return max(1, int(r.headers.get("Retry-After", default)))
    except ValueError:
        return default


def check(r: httpx.Response, ok: tuple[int, ...] = (200, 201, 204, 206)) -> httpx.Response:
    if r.status_code in ok:
        return r
    text = r.text.lower()[:2000]
    if r.status_code == 429 or (r.status_code in (403, 503) and any(q in text for q in QUOTA_REASONS)):
        raise QuotaExceeded(retry_after(r))
    if r.status_code >= 500 or r.status_code in (408, 409):
        raise ProviderError(f"HTTP {r.status_code}")
    # 401/403/404 etc. are not transient: retrying will not help, so surface a clear message without the body.
    raise ProviderError(f"HTTP {r.status_code} (not retryable; check token scope and that the item still exists)")


def client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(60, connect=15), follow_redirects=False)
