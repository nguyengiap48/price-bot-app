"""FPT Shop: JSON-LD Product cho giá bán; giá niêm yết là phần tử gạch ngang đầu tiên."""
import re
from urllib.parse import parse_qs, urlsplit

import httpx
from bs4 import BeautifulSoup

from app.shops.base import (
    NON_PRODUCT_SECTIONS, NotFound, ParsedUrl, ParseError, ProductSnapshot, ShopAdapter, bare_host, normalize_list_price,
)
from app.shops.http import get_or_raise
from app.shops.jsonld import extract_jsonld, find_by_type, first_image, is_in_stock, parse_vnd

_PATH_RE = re.compile(r"^/([a-z0-9-]+)/([a-z0-9-]+)/?$")


def first_struck_price(html: str, tag: str | None = None, class_contains: str | None = None) -> int | None:
    """Giá trong phần tử gạch ngang đầu tiên (theo tên thẻ hoặc class) có chứa số tiền."""
    soup = BeautifulSoup(html, "lxml")
    if tag:
        candidates = soup.find_all(tag)
    else:
        candidates = soup.find_all(class_=lambda c: bool(c) and class_contains in c)
    for el in candidates:
        value = parse_vnd(el.get_text(" ", strip=True))
        if value:
            return value
    return None


def _sku_display_name(html: str, sku: str) -> str | None:
    """Tên phiên bản trong dữ liệu Next.js của trang: {"sku":"…","slug":"…","skuDisplayName":"…"}."""
    m = re.search(r'\\?"sku\\?"\s*:\s*\\?"' + re.escape(sku) + r'\\?"[^{}]*?\\?"skuDisplayName\\?"\s*:\s*\\?"([^"\\]+)', html)
    return m.group(1) if m else None


class FptShopAdapter(ShopAdapter):
    shop = "fptshop"
    hosts = frozenset({"fptshop.com.vn"})

    def parse_url(self, url: str) -> ParsedUrl | None:
        if bare_host(url) not in self.hosts:
            return None
        parts = urlsplit(url)
        m = _PATH_RE.match(parts.path.lower())
        if not m or m.group(1) in NON_PRODUCT_SECTIONS:
            return None
        external_id = f"{m.group(1)}/{m.group(2)}"
        # Màu/phiên bản cùng path phân biệt bằng ?sku= (dung lượng nằm ở path: -256gb, -512gb...)
        sku = parse_qs(parts.query).get("sku", [""])[0]
        if not sku.isdigit():
            sku = ""
        canonical = f"https://fptshop.com.vn/{external_id}" + (f"?sku={sku}" if sku else "")
        return ParsedUrl(self.shop, external_id, sku, canonical)

    async def fetch(self, client: httpx.AsyncClient, product: ParsedUrl) -> ProductSnapshot:
        html = (await get_or_raise(client, product.canonical_url)).text
        item = find_by_type(extract_jsonld(html), "Product")
        offers = item.get("offers") if item else None
        if isinstance(offers, list):
            offers = offers[0] if offers else None
        price = parse_vnd(offers.get("price")) if isinstance(offers, dict) else None
        if not price:
            raise ParseError(f"FPT Shop: không thấy JSON-LD Product có giá ({product.canonical_url})")
        if product.variant_id and str(item.get("sku") or "") != product.variant_id:
            # sku không còn bán: trang rơi về sku mặc định, không được ghi giá của sku khác
            raise NotFound(f"FPT Shop: không còn biến thể sku {product.variant_id}")
        return ProductSnapshot(
            title=str(item.get("name") or "").strip(),
            price=price,
            list_price=normalize_list_price(price, first_struck_price(html, class_contains="line-through")),
            in_stock=is_in_stock(offers.get("availability")),
            image_url=first_image(item.get("image")),
            variant_label=_sku_display_name(html, product.variant_id) if product.variant_id else None,
        )
