import gzip
from pathlib import Path

import httpx
import pytest

from app.config import settings
from app.shops import get_adapter, parse_product_url
from app.shops.base import NotFound, ParsedUrl, ParseError
from app.shops.http import create_shop_client

FIXTURES = Path(__file__).parent / "fixtures" / "shops"


def _client():
    html = gzip.decompress((FIXTURES / "tgdd_iphone-17-pro.html.gz").read_bytes())
    return create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html)))


def test_parse_url_tgdd_keeps_code():
    a = parse_product_url("https://m.thegioididong.com/dtdd/iphone-17-pro?code=0131491004713&utm_source=zalo")
    assert a == ParsedUrl("tgdd", "dtdd/iphone-17-pro", "0131491004713",
                          "https://www.thegioididong.com/dtdd/iphone-17-pro?code=0131491004713")


@pytest.mark.parametrize("url,title,in_stock", [
    ("https://www.thegioididong.com/dtdd/iphone-17-pro", "iPhone 17 Pro 256GB Xanh Đậm", True),
    ("https://www.thegioididong.com/dtdd/iphone-17-pro?code=0131491004713", "iPhone 17 Pro 256GB Cam Vũ Trụ", True),
    ("https://www.thegioididong.com/dtdd/iphone-17-pro?code=0131491004714", "iPhone 17 Pro 256GB Bạc", False),
])
async def test_fetch_tgdd_variants(url, title, in_stock):
    snap = await get_adapter("tgdd").fetch(_client(), parse_product_url(url))
    assert (snap.title, snap.price, snap.list_price, snap.in_stock, snap.variant_label) == (
        title, 31990000, 34990000, in_stock, title)
    assert snap.image_url.startswith("https://cdn.tgdd.vn/Products/Images/42/342676/")


async def test_fetch_tgdd_unknown_code_is_not_found():
    with pytest.raises(NotFound):
        await get_adapter("tgdd").fetch(_client(), parse_product_url("https://www.thegioididong.com/dtdd/iphone-17-pro?code=999"))


async def test_fetch_tgdd_wrong_province_is_parse_error(monkeypatch):
    monkeypatch.setattr(settings, "TGDD_PROVINCE_ID", 1)
    with pytest.raises(ParseError):
        await get_adapter("tgdd").fetch(_client(), parse_product_url("https://www.thegioididong.com/dtdd/iphone-17-pro"))
