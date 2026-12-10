"""HTTP client dùng chung cho adapter: User-Agent định danh, timeout, phân loại lỗi."""
import httpx

from app.config import settings
from app.shops.base import Blocked, NotFound, Transient

TIMEOUT_SECONDS = 15.0


def create_shop_client(
    user_agent: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
        headers={"User-Agent": user_agent or settings.SHOP_USER_AGENT, "Accept-Language": "vi-VN,vi;q=0.9"},
        transport=transport,
    )


async def get_or_raise(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    try:
        resp = await client.get(url, **kwargs)
    except (httpx.TimeoutException, httpx.TransportError) as exc:
        raise Transient(f"{url}: {exc!r}") from exc
    if resp.status_code in (404, 410):
        raise NotFound(f"{url}: HTTP {resp.status_code}")
    if resp.status_code in (403, 429):
        raise Blocked(f"{url}: HTTP {resp.status_code}")
    if resp.status_code != 200:
        raise Transient(f"{url}: HTTP {resp.status_code}")
    return resp
