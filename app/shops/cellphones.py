"""CellphoneS: JSON-LD Product cho giá bán; giá niêm yết trong dữ liệu Next.js của trang."""
import re
from urllib.parse import urlsplit

import httpx

from app.shops.base import ParsedUrl, ParseError, ProductSnapshot, ShopAdapter, bare_host, normalize_list_price
from app.shops.http import get_or_raise
from app.shops.jsonld import extract_jsonld, find_by_type, first_image, is_in_stock, parse_vnd

_PATH_RE = re.compile(r"^/([a-z0-9-]+)\.html$")
# Trong self.__next_f dữ liệu bị escape: \"display_root_price\":39990000,\"display_price\":33990000
_ROOT_PRICE_RE = re.compile(r'display_root_price\\?"\s*:\s*(\d+)\s*,\s*\\?"display_price\\?"\s*:\s*(\d+)')


class CellphonesAdapter(ShopAdapter):
    shop = "cellphones"
    hosts = frozenset({"cellphones.com.vn"})

    def parse_url(self, url: str) -> ParsedUrl | None:
        if bare_host(url) not in self.hosts:
            return None
        m = _PATH_RE.match(urlsplit(url).path.lower())
        if not m:
            return None
        slug = m.group(1)
        return ParsedUrl(self.shop, slug, "", f"https://cellphones.com.vn/{slug}.html")

    async def fetch(self, client: httpx.AsyncClient, product: ParsedUrl) -> ProductSnapshot:
        html = (await get_or_raise(client, product.canonical_url)).text
        item = find_by_type(extract_jsonld(html), "Product")
        offers = item.get("offers") if item else None
        if isinstance(offers, list):
            offers = offers[0] if offers else None
        price = parse_vnd(offers.get("price")) if isinstance(offers, dict) else None
        if not price:
            raise ParseError(f"CellphoneS: không thấy JSON-LD Product có giá ({product.canonical_url})")
        list_price = None
        for m in _ROOT_PRICE_RE.finditer(html):
            if int(m.group(2)) == price:
                list_price = int(m.group(1))
                break
        return ProductSnapshot(
            title=str(item.get("name") or "").strip(),
            price=price,
            list_price=normalize_list_price(price, list_price),
            in_stock=is_in_stock(offers.get("availability")),
            image_url=first_image(item.get("image")),
        )
