import httpx
import pytest

from app.shops import UnsupportedUrl, parse_product_url, resolve_and_parse
from app.shops.base import Blocked, NotFound, Transient, normalize_list_price
from app.shops.http import create_shop_client, get_or_raise


@pytest.mark.parametrize("status,exc", [(404, NotFound), (410, NotFound), (403, Blocked), (429, Blocked), (503, Transient)])
async def test_get_or_raise_maps_status(status, exc):
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(status)))
    with pytest.raises(exc):
        await get_or_raise(client, "https://tiki.vn/x")


async def test_get_or_raise_maps_timeout_to_transient():
    def boom(request):
        raise httpx.ReadTimeout("slow", request=request)

    client = create_shop_client(transport=httpx.MockTransport(boom))
    with pytest.raises(Transient):
        await get_or_raise(client, "https://tiki.vn/x")


async def test_shop_client_sends_identifying_user_agent():
    seen = []
    client = create_shop_client(transport=httpx.MockTransport(lambda r: seen.append(r.headers["user-agent"]) or httpx.Response(200)))
    await get_or_raise(client, "https://tiki.vn/x")
    assert seen == ["Mozilla/5.0 (compatible; PriceBot/1.0)"]


def test_normalize_list_price():
    assert normalize_list_price(100, 120) == 120
    assert normalize_list_price(100, 100) is None
    assert normalize_list_price(100, None) is None


def test_parse_product_url_rejects_unknown_shop():
    with pytest.raises(UnsupportedUrl):
        parse_product_url("https://www.lazada.vn/products/abc-i1.html")
    with pytest.raises(UnsupportedUrl):
        parse_product_url("not a url")


async def test_resolve_short_link_follows_redirect():
    def handler(r):
        if r.url.host == "ti.ki":
            return httpx.Response(302, headers={"Location": "https://tiki.vn/apple-iphone-17-pro-p278628812.html?spid=278630772&utm_source=x"})
        return httpx.Response(200)

    client = create_shop_client(transport=httpx.MockTransport(handler))
    parsed = await resolve_and_parse("https://ti.ki/AbCd", client)
    assert (parsed.shop, parsed.external_id, parsed.variant_id) == ("tiki", "278628812", "278630772")


def test_normalize_list_price_rejects_implausible():
    assert normalize_list_price(100, 300) == 300
    assert normalize_list_price(100, 301) is None
