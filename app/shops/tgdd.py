"""Thế Giới Di Động: JSON-LD ProductGroup, mỗi biến thể có sku = tham số `code` trên link."""
import re
from urllib.parse import parse_qs, urlsplit

import httpx

from app.config import settings
from app.shops.base import (
    NON_PRODUCT_SECTIONS, NotFound, ParsedUrl, ParseError, ProductSnapshot, ShopAdapter, bare_host, normalize_list_price,
)
from app.shops.fptshop import first_struck_price
from app.shops.http import get_or_raise
from app.shops.jsonld import extract_jsonld, find_by_type, first_image, is_in_stock, parse_vnd

_PATH_RE = re.compile(r"^/([a-z0-9-]+)/([a-z0-9-]+)/?$")
# Trang ghi khu vực giá: "province":{"id":1027,...} (có thể bị escape trong dữ liệu Next.js)
_PROVINCE_RE = re.compile(r'province\\?"\s*:\s*\{\\?"id\\?"\s*:\s*(\d+)')


class TgddAdapter(ShopAdapter):
    shop = "tgdd"
    hosts = frozenset({"thegioididong.com"})

    def parse_url(self, url: str) -> ParsedUrl | None:
        if bare_host(url) not in self.hosts:
            return None
        parts = urlsplit(url)
        m = _PATH_RE.match(parts.path.lower())
        if not m or m.group(1) in NON_PRODUCT_SECTIONS:
            return None
        external_id = f"{m.group(1)}/{m.group(2)}"
        code = parse_qs(parts.query).get("code", [""])[0]
        if not code.isdigit():
            code = ""
        canonical = f"https://www.thegioididong.com/{external_id}" + (f"?code={code}" if code else "")
        return ParsedUrl(self.shop, external_id, code, canonical)

    async def fetch(self, client: httpx.AsyncClient, product: ParsedUrl) -> ProductSnapshot:
        html = (await get_or_raise(client, product.canonical_url)).text
        province = _PROVINCE_RE.search(html)
        if province and int(province.group(1)) != settings.TGDD_PROVINCE_ID:
            raise ParseError(f"TGDĐ: sai khu vực giá (trang là tỉnh {province.group(1)})")

        group = find_by_type(extract_jsonld(html), "ProductGroup")
        variants = [v for v in (group or {}).get("hasVariant") or [] if isinstance(v, dict) and isinstance(v.get("offers"), dict)]
        if not variants:
            raise ParseError(f"TGDĐ: không thấy JSON-LD ProductGroup có biến thể ({product.canonical_url})")
        if product.variant_id:
            chosen = next((v for v in variants if str(v.get("sku")) == product.variant_id), None)
            if chosen is None:
                raise NotFound(f"TGDĐ: không còn biến thể {product.variant_id}")
        else:
            chosen = variants[0]

        offers = chosen["offers"]
        price = parse_vnd(offers.get("price"))
        if not price:
            raise ParseError(f"TGDĐ: biến thể {chosen.get('sku')} không có giá")
        name = str(chosen.get("name") or "").strip()
        return ProductSnapshot(
            title=name,
            price=price,
            list_price=normalize_list_price(price, first_struck_price(html, tag="del")),
            in_stock=is_in_stock(offers.get("availability")),
            image_url=first_image(chosen.get("image")),
            variant_label=name or None,
        )
