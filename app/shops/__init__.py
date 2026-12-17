"""Adapter cho các sàn: nhận diện link, chuẩn hóa, và lấy giá sản phẩm."""
import httpx

from app.shops.base import ParsedUrl, ShopAdapter, UnsupportedUrl, bare_host
from app.shops.cellphones import CellphonesAdapter
from app.shops.fptshop import FptShopAdapter
from app.shops.shopee import ShopeeAdapter
from app.shops.tgdd import TgddAdapter
from app.shops.tiki import TikiAdapter

ADAPTERS: list[ShopAdapter] = [TikiAdapter(), CellphonesAdapter(), FptShopAdapter(), TgddAdapter(), ShopeeAdapter()]
SHOP_CODES: frozenset[str] = frozenset(a.shop for a in ADAPTERS)
# Sàn chỉ được đọc bởi máy đọc (extension), không qua hàng đợi cào
AGENT_SHOPS: frozenset[str] = frozenset(a.shop for a in ADAPTERS if a.agent_only)

# Link rút gọn: phải mở (theo redirect) mới biết sản phẩm thật
SHORT_LINK_HOSTS = frozenset({"ti.ki", "s.shopee.vn"})
SHORT_LINK_MSG = "Không mở được link rút gọn. Hãy mở link trong trình duyệt rồi gửi link đầy đủ của sản phẩm."

__all__ = [
    "ADAPTERS", "AGENT_SHOPS", "SHOP_CODES", "SHORT_LINK_HOSTS", "SHORT_LINK_MSG", "ParsedUrl", "ShortLinkUnresolved",
    "UnsupportedUrl", "get_adapter", "is_agent_shop", "parse_product_url", "resolve_and_parse",
]


class ShortLinkUnresolved(UnsupportedUrl):
    """Link rút gọn không mở được hoặc không dẫn tới trang sản phẩm."""


def is_agent_shop(shop: str) -> bool:
    return shop in AGENT_SHOPS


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
            raise ShortLinkUnresolved(url) from exc
        try:
            return parse_product_url(str(resp.url))
        except UnsupportedUrl:
            raise ShortLinkUnresolved(url) from None
    return parse_product_url(url)
