import gzip
from pathlib import Path

import httpx
import pytest

from app.shops import UnsupportedUrl, get_adapter, parse_product_url
from app.shops.base import ParsedUrl, ParseError, ProductSnapshot
from app.shops.http import create_shop_client
from app.shops.jsonld import extract_jsonld, first_image, parse_vnd

FIXTURES = Path(__file__).parent / "fixtures" / "shops"


def test_parse_vnd_variants():
    values = (33990000, "33990000", "34.990.000đ", "34.990.000 đ", "", None)
    assert [parse_vnd(v) for v in values] == [33990000] * 2 + [34990000] * 2 + [None] * 2
    assert parse_vnd("33990000.00") == 33990000
    assert parse_vnd("62251.0000") == 62251


def test_extract_jsonld_skips_broken_blocks_and_flattens_lists():
    html = ('<script type="application/ld+json">{bad json</script>'
            '<script type="application/ld+json">[{"@type":"A"},{"@type":"B"}]</script>')
    assert [i["@type"] for i in extract_jsonld(html)] == ["A", "B"]


def test_first_image_shapes():
    assert first_image("u") == "u"
    assert first_image(["u1", "u2"]) == "u1"
    assert first_image([{"@type": "ImageObject", "url": "u3"}]) == "u3"
    assert first_image(None) is None


def test_parse_url_cellphones():
    a = parse_product_url("https://cellphones.com.vn/iphone-17-pro-max.html?utm_source=google&gclid=1")
    assert a == ParsedUrl("cellphones", "iphone-17-pro-max", "", "https://cellphones.com.vn/iphone-17-pro-max.html")
    with pytest.raises(UnsupportedUrl):
        parse_product_url("https://cellphones.com.vn/mobile/apple.html")


async def test_fetch_cellphones_from_fixture():
    html = gzip.decompress((FIXTURES / "cellphones_iphone-17-pro-max.html.gz").read_bytes())
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html)))
    snap = await get_adapter("cellphones").fetch(client, parse_product_url("https://cellphones.com.vn/iphone-17-pro-max.html"))
    assert snap == ProductSnapshot(
        "iPhone 17 Pro Max 256GB | Chính hãng", 33990000, 39990000, True,
        "https://cdn2.cellphones.com.vn/200x/media/catalog/product/i/p/iphone-17-pro-max_3.jpg",
    )


async def test_cellphones_without_jsonld_raises_parse_error():
    client = create_shop_client(transport=httpx.MockTransport(
        lambda r: httpx.Response(200, text="<html><body>đổi giao diện</body></html>")))
    with pytest.raises(ParseError):
        await get_adapter("cellphones").fetch(client, parse_product_url("https://cellphones.com.vn/x.html"))


async def test_cellphones_out_of_stock():
    html = ('<script type="application/ld+json">{"@type":"Product","name":"A","offers":{"price":"100",'
            '"availability":"https://schema.org/OutOfStock"}}</script>')
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=html)))
    snap = await get_adapter("cellphones").fetch(client, parse_product_url("https://cellphones.com.vn/a.html"))
    assert (snap.price, snap.in_stock, snap.list_price) == (100, False, None)


def test_parse_vnd_takes_first_money_token():
    # Final review #5: không ghép mọi chữ số trong câu thành một số khổng lồ
    assert parse_vnd("Giảm 8% còn 31.990.000đ") == 31990000
    assert parse_vnd("34.990.000đ 1.388.000đ") == 34990000
