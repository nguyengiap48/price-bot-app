import gzip
from pathlib import Path

import httpx
import pytest

from app.shops import UnsupportedUrl, get_adapter, parse_product_url
from app.shops.base import NotFound, ParsedUrl, ProductSnapshot
from app.shops.http import create_shop_client

FIXTURES = Path(__file__).parent / "fixtures" / "shops"


def test_parse_url_fptshop():
    assert parse_product_url("https://fptshop.com.vn/dien-thoai/iphone-17-pro?utm_campaign=x") == ParsedUrl(
        "fptshop", "dien-thoai/iphone-17-pro", "", "https://fptshop.com.vn/dien-thoai/iphone-17-pro")
    with pytest.raises(UnsupportedUrl):
        parse_product_url("https://fptshop.com.vn/dien-thoai")


async def test_fetch_fptshop_from_fixture():
    html = gzip.decompress((FIXTURES / "fptshop_iphone-17-pro.html.gz").read_bytes())
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html)))
    snap = await get_adapter("fptshop").fetch(client, parse_product_url("https://fptshop.com.vn/dien-thoai/iphone-17-pro"))
    assert snap == ProductSnapshot(
        "iPhone 17 Pro", 31990000, 34990000, True,
        "https://cdn2.fptshop.com.vn/unsafe/iphone_17_pro_deep_blue_1_4ba1759e35.png",
    )


async def test_fptshop_404_is_not_found():
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(NotFound):
        await get_adapter("fptshop").fetch(client, parse_product_url("https://fptshop.com.vn/dien-thoai/khong-co"))
