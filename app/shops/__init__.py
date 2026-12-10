"""Adapter cho các sàn: nhận diện link, chuẩn hóa, và lấy giá sản phẩm."""
import httpx

from app.shops.base import ParsedUrl, ShopAdapter, UnsupportedUrl, bare_host
from app.shops.cellphones import CellphonesAdapter
from app.shops.fptshop import FptShopAdapter
from app.shops.tgdd import TgddAdapter
from app.shops.tiki import TikiAdapter

ADAPTERS: list[ShopAdapter] = [TikiAdapter(), CellphonesAdapter(), FptShopAdapter(), TgddAdapter()]
SHOP_CODES: frozenset[str] = frozenset(a.shop for a in ADAPTERS)

# Link rút gọn: phải mở (theo redirect) mới biết sản phẩm thật
SHORT_LINK_HOSTS = frozenset({"ti.ki"})

__all__ = [
    "ADAPTERS", "SHOP_CODES", "SHORT_LINK_HOSTS", "ParsedUrl", "UnsupportedUrl",
    "get_adapter", "parse_product_url", "resolve_and_parse",
]


def get_adapter(shop: str) -> ShopAdapter:
    for adapter in ADAPTERS:
        if adapter.shop == shop:
            return adapter
    raise KeyError(shop)


def parse_product_url(url: str) -> ParsedUrl:
    url = (url or "").strip()
    if not url.lower().startswith(("http://", "https://")):
        raise UnsupportedUrl(url)
    for adapter in ADAPTERS:
        parsed = adapter.parse_url(url)
        if parsed is not None:
            return parsed
    raise UnsupportedUrl(url)


async def resolve_and_parse(url: str, client: httpx.AsyncClient) -> ParsedUrl:
    url = (url or "").strip()
    if url.lower().startswith(("http://", "https://")) and bare_host(url) in SHORT_LINK_HOSTS:
        try:
            resp = await client.get(url)
        except httpx.HTTPError as exc:
            raise UnsupportedUrl(url) from exc
        url = str(resp.url)
    return parse_product_url(url)
