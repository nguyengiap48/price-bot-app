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


def _fpt_client():
    html = gzip.decompress((FIXTURES / "fptshop_iphone-17-pro.html.gz").read_bytes())
    return create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html)))


def test_parse_url_fptshop_keeps_sku():
    # Final review #1: màu/biến thể của FPT nằm ở ?sku= — bỏ đi sẽ theo dõi nhầm giá bản mặc định
    assert parse_product_url("https://fptshop.com.vn/dien-thoai/iphone-17-pro-512gb?utm_source=x&sku=00921745") == ParsedUrl(
        "fptshop", "dien-thoai/iphone-17-pro-512gb", "00921745",
        "https://fptshop.com.vn/dien-thoai/iphone-17-pro-512gb?sku=00921745")
    assert parse_product_url("https://fptshop.com.vn/dien-thoai/iphone-17-pro?sku=abc").variant_id == ""


async def test_fptshop_selected_sku_has_variant_label():
    snap = await get_adapter("fptshop").fetch(
        _fpt_client(), parse_product_url("https://fptshop.com.vn/dien-thoai/iphone-17-pro?sku=00921741"))
    assert (snap.price, snap.variant_label) == (31990000, "iPhone 17 Pro 256GB")


async def test_fptshop_sku_not_served_is_not_found():
    # Trang trả JSON-LD của sku mặc định khi sku yêu cầu không còn: không được ghi nhầm giá
    with pytest.raises(NotFound):
        await get_adapter("fptshop").fetch(
            _fpt_client(), parse_product_url("https://fptshop.com.vn/dien-thoai/iphone-17-pro?sku=00921739"))


@pytest.mark.parametrize("url", [
    "https://fptshop.com.vn/tin-tuc/iphone-17-pro-review",
    "https://fptshop.com.vn/khuyen-mai/black-friday",
    "https://www.thegioididong.com/tin-tuc/abc-1234567",
    "https://www.thegioididong.com/game-app/abc-1234",
])
def test_non_product_sections_rejected(url):
    # Final review #2: link tin tức/khuyến mãi không phải sản phẩm, không được tạo dòng cào mãi mãi
    with pytest.raises(UnsupportedUrl):
        parse_product_url(url)
