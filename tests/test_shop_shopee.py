import httpx
import pytest

from app.shops import ShortLinkUnresolved, get_adapter, is_agent_shop, parse_product_url, resolve_and_parse
from app.shops.base import UnsupportedUrl


@pytest.mark.parametrize("url", [
    "https://shopee.vn/Tai-nghe-bluetooth-X87-i.1541796848.52157713787",
    "https://shopee.vn/Tai-nghe-bluetooth-X87-i.1541796848.52157713787?sp_atk=abc&xptdk=1",
    "https://shopee.vn/product/1541796848/52157713787",
    "https://www.shopee.vn/product/1541796848/52157713787/",
])
def test_parse_shopee_urls(url):
    p = parse_product_url(url)
    assert (p.shop, p.external_id, p.variant_id) == ("shopee", "1541796848.52157713787", "")
    assert p.canonical_url == "https://shopee.vn/product/1541796848/52157713787"


@pytest.mark.parametrize("url", [
    "https://shopee.vn/", "https://shopee.vn/flash_sale",
    "https://shopee.vn/search?keyword=x", "https://shopee.vn/shop/123",
])
def test_non_product_shopee_urls_rejected(url):
    with pytest.raises(UnsupportedUrl):
        parse_product_url(url)


def test_shopee_is_agent_only():
    assert is_agent_shop("shopee") and not is_agent_shop("tiki")
    assert get_adapter("shopee").agent_only is True
    assert get_adapter("tiki").agent_only is False


async def test_fetch_is_never_called():
    with pytest.raises(NotImplementedError):
        await get_adapter("shopee").fetch(None, parse_product_url("https://shopee.vn/product/1/2"))


async def test_short_link_blocked_gives_specific_error():
    transport = httpx.MockTransport(lambda req: httpx.Response(403, json={"error": 90309999}))
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        with pytest.raises(ShortLinkUnresolved):
            await resolve_and_parse("https://s.shopee.vn/AbC123", client)


async def test_short_link_redirect_to_product_resolves():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "s.shopee.vn":
            return httpx.Response(302, headers={"location": "https://shopee.vn/x-i.11.22?sp=1"})
        return httpx.Response(200, text="ok")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        p = await resolve_and_parse("https://s.shopee.vn/AbC123", client)
    assert p.external_id == "11.22"
