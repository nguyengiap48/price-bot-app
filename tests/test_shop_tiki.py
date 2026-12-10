import json
from pathlib import Path

import httpx
import pytest

from app.shops import get_adapter, parse_product_url
from app.shops.base import ParsedUrl, ParseError, ProductSnapshot
from app.shops.http import create_shop_client

FIXTURES = Path(__file__).parent / "fixtures" / "shops"


def test_parse_url_tiki_drops_tracking_keeps_spid():
    a = parse_product_url("https://tiki.vn/apple-iphone-17-pro-p278628812.html?spid=278630772&utm_source=fb&itm_campaign=x")
    b = parse_product_url("https://www.tiki.vn/product-p278628812.html?itm_medium=y&spid=278630772")
    assert a == b == ParsedUrl("tiki", "278628812", "278630772", "https://tiki.vn/product-p278628812.html?spid=278630772")


def test_parse_url_tiki_without_spid():
    assert parse_product_url("https://tiki.vn/abc-p123.html").variant_id == ""


async def test_fetch_tiki_from_fixture():
    body = (FIXTURES / "tiki_278628812.json").read_bytes()
    seen = []

    def handler(r):
        seen.append(str(r.url))
        return httpx.Response(200, content=body)

    snap = await get_adapter("tiki").fetch(
        create_shop_client(transport=httpx.MockTransport(handler)),
        parse_product_url("https://tiki.vn/p-p278628812.html?spid=278630772"),
    )
    assert seen == ["https://tiki.vn/api/v2/products/278628812?platform=web&spid=278630772"]
    assert snap == ProductSnapshot(
        "Apple iPhone 17 Pro", 30350000, None, True,
        "https://salt.tikicdn.com/cache/280x280/ts/product/1d/5d/d1/3110f40a082220366ea047f174a2e837.jpg",
        "Tiki Trading",
    )


async def test_fetch_tiki_out_of_stock_and_list_price():
    data = json.loads((FIXTURES / "tiki_278628812.json").read_text(encoding="utf-8"))
    data.update(inventory_status="out_of_stock", list_price=35000000)
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=data)))
    snap = await get_adapter("tiki").fetch(client, parse_product_url("https://tiki.vn/p-p278628812.html"))
    assert (snap.in_stock, snap.list_price) == (False, 35000000)


async def test_fetch_tiki_missing_price_is_parse_error():
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"name": "x"})))
    with pytest.raises(ParseError):
        await get_adapter("tiki").fetch(client, parse_product_url("https://tiki.vn/p-p1.html"))
