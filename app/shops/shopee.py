"""Shopee: chỉ nhận diện link. Giá do máy đọc (extension Chrome) gửi về, server không bao giờ gọi Shopee."""
import re
from urllib.parse import urlsplit

import httpx

from app.shops.base import ParsedUrl, ProductSnapshot, ShopAdapter, bare_host

_SLUG_RE = re.compile(r"-i\.(\d+)\.(\d+)/?$")
_PRODUCT_RE = re.compile(r"^/product/(\d+)/(\d+)/?$")


class ShopeeAdapter(ShopAdapter):
    shop = "shopee"
    hosts = frozenset({"shopee.vn"})
    agent_only = True

    def parse_url(self, url: str) -> ParsedUrl | None:
        if bare_host(url) not in self.hosts:
            return None
        path = urlsplit(url).path
        m = _SLUG_RE.search(path) or _PRODUCT_RE.match(path)
        if not m:
            return None
        shop_id, item_id = m.group(1), m.group(2)
        return ParsedUrl(self.shop, f"{shop_id}.{item_id}", "", f"https://shopee.vn/product/{shop_id}/{item_id}")

    async def fetch(self, client: httpx.AsyncClient, product: ParsedUrl) -> ProductSnapshot:
        raise NotImplementedError("Shopee chỉ được đọc bởi máy đọc")
