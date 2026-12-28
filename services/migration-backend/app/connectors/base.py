"""Shared HTTP handling for cloud connectors: maps provider failures onto the copier's error types, retries reads that hit a
passing problem, and renews an expired access token in the middle of a long run."""
import asyncio
from typing import Awaitable, Callable

import httpx

from ..cloudcopy import DestinationFull, ProviderError, QuotaExceeded

RATE_REASONS = ("ratelimitexceeded", "activitylimitreached", "throttled")          # "slow down": over in a minute or so
QUOTA_REASONS = ("dailylimitexceeded", "quotaexceeded")                            # used up for hours
FULL_REASONS = ("storagequotaexceeded", "insufficient_space", "quotalimitreached") # no room left: waiting does not help
RATE_WAIT, QUOTA_WAIT = 60, 3600
READ_METHODS = ("GET", "PROPFIND")
READ_TRIES = 3


def retry_after(r: httpx.Response, default: int = QUOTA_WAIT) -> int:
    try:
        return max(1, int(r.headers.get("Retry-After", default)))
    except ValueError:
        return default


def check(r: httpx.Response, ok: tuple[int, ...] = (200, 201, 204, 206)) -> httpx.Response:
    if r.status_code in ok:
        return r
    text = r.text.lower()[:2000]
    if r.status_code == 507 or (r.status_code in (403, 409) and any(q in text for q in FULL_REASONS)):
        raise DestinationFull()
    if r.status_code in (403, 503) and any(q in text for q in RATE_REASONS):
        raise QuotaExceeded(retry_after(r, RATE_WAIT))
    if r.status_code in (403, 429, 503) and any(q in text for q in QUOTA_REASONS):
        raise QuotaExceeded(retry_after(r))
    if r.status_code == 429:
        raise QuotaExceeded(retry_after(r, RATE_WAIT))
    if r.status_code >= 500 or r.status_code in (408, 409):
        raise ProviderError(f"HTTP {r.status_code}")
    # 401/403/404 etc. are not transient: retrying will not help, so surface a clear message without the body.
    raise ProviderError(f"HTTP {r.status_code} (not retryable; check token scope and that the item still exists)")


class ProviderClient(httpx.AsyncClient):
    """`renew` (set by cloudcopy.make_provider for saved connections) fetches a fresh access token. Google's and Microsoft's
    last about an hour, less than one large file or a batch of them can take."""
    renew: Callable[[], Awaitable[str]] | None = None
    _fresh: str | None = None

    async def send(self, request: httpx.Request, **kw) -> httpx.Response:
        ours = request.headers.get("Authorization", "").startswith("Bearer ")     # never add a token to a pre-authenticated address
        if ours and self._fresh:
            request.headers["Authorization"] = f"Bearer {self._fresh}"
        r = await self._send_with_retry(request, **kw)
        if r.status_code == 401 and ours and self.renew:
            self._fresh = await self.renew()
            request.headers["Authorization"] = f"Bearer {self._fresh}"
            r = await self._send_with_retry(request, **kw)
        return r

    async def _send_with_retry(self, request: httpx.Request, **kw) -> httpx.Response:
        tries = READ_TRIES if request.method in READ_METHODS else 1                # writes are retried by the copier, whole file
        for n in range(1, tries + 1):
            try:
                r = await super().send(request, **kw)
                if r.status_code < 500 or n == tries:
                    return r
            except httpx.TransportError:
                if n == tries:
                    raise ProviderError("the connection to the provider failed") from None
            await asyncio.sleep(2 ** (n - 1))


def client(transport: httpx.AsyncBaseTransport | None = None) -> ProviderClient:
    return ProviderClient(transport=transport, timeout=httpx.Timeout(60, connect=15), follow_redirects=False)
