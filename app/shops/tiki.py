"""Tiki: dùng API JSON công khai https://tiki.vn/api/v2/products/<id>."""
import re
from urllib.parse import parse_qs, urlsplit

import httpx

from app.shops.base import ParsedUrl, ParseError, ProductSnapshot, ShopAdapter, bare_host, normalize_list_price
from app.shops.http import get_or_raise

_PATH_RE = re.compile(r"-p(\d+)\.html$")


class TikiAdapter(ShopAdapter):
    shop = "tiki"
    hosts = frozenset({"tiki.vn"})

    def parse_url(self, url: str) -> ParsedUrl | None:
        if bare_host(url) not in self.hosts:
            return None
        parts = urlsplit(url)
        m = _PATH_RE.search(parts.path)
        if not m:
            return None
        product_id = m.group(1)
        spid = parse_qs(parts.query).get("spid", [""])[0]
        if not spid.isdigit():
            spid = ""
        canonical = f"https://tiki.vn/product-p{product_id}.html" + (f"?spid={spid}" if spid else "")
        return ParsedUrl(self.shop, product_id, spid, canonical)

    async def fetch(self, client: httpx.AsyncClient, product: ParsedUrl) -> ProductSnapshot:
        params = {"platform": "web"}
        if product.variant_id:
            params["spid"] = product.variant_id
        resp = await get_or_raise(client, f"https://tiki.vn/api/v2/products/{product.external_id}", params=params)
        try:
            data = resp.json()
        except ValueError as exc:
            raise ParseError(f"Tiki trả về không phải JSON: {exc}") from exc
        price = data.get("price") if isinstance(data, dict) else None
        if not isinstance(price, int) or isinstance(price, bool) or price <= 0:
            raise ParseError(f"Tiki thiếu giá hợp lệ cho sản phẩm {product.external_id}")
        candidates = [v for v in (data.get("list_price"), data.get("original_price")) if isinstance(v, int)]
        seller = data.get("current_seller") or {}
        return ProductSnapshot(
            title=str(data.get("name") or "").strip(),
            price=price,
            list_price=normalize_list_price(price, max(candidates) if candidates else None),
            in_stock=data.get("inventory_status") == "available",
            image_url=data.get("thumbnail_url"),
            variant_label=seller.get("name") if isinstance(seller, dict) else None,
        )
