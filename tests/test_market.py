import redis.asyncio as aioredis

from app.api.market import compute_spread
from app.api.schemas import Quote
from app.db import cache_latest_prices


def _q(symbol: str, price: int) -> Quote:
    return Quote(symbol=symbol, name=symbol, buy_price=price, sell_price=price, unit=None)


def test_compute_spread():
    assert compute_spread([_q("vang_sjc", 120_000_000), _q("xau_vnd", 100_000_000)]) == 20_000_000


def test_compute_spread_missing_symbol():
    assert compute_spread([_q("vang_sjc", 1)]) is None


async def test_market_empty_install(api_client):
    r = await api_client.get("/api/market")
    assert r.status_code == 200
    assert r.json() == {"quotes": [], "spread_sjc_world": None, "source": "none"}


async def test_market_from_cache(api_client, app_obj):
    await cache_latest_prices(app_obj.state.redis, [
        {"symbol": "vang_sjc", "name": "Vàng SJC (VN)", "buy_price": 118, "sell_price": 120,
         "unit": "VND/lượng", "source_url": "x"},
        {"symbol": "xau_vnd", "name": "Vàng Thế Giới quy đổi", "buy_price": 100, "sell_price": 100,
         "unit": "VND/lượng", "source_url": "x"},
    ])
    body = (await api_client.get("/api/market")).json()
    assert body["source"] == "cache"
    assert body["spread_sjc_world"] == 20
    assert body["quotes"][0] == {"symbol": "vang_sjc", "name": "Vàng SJC (VN)", "buy_price": 118,
                                 "sell_price": 120, "unit": "VND/lượng"}


async def test_market_falls_back_to_db_when_redis_down(api_client, app_obj, seed_prices):
    app_obj.state.redis = aioredis.from_url("redis://localhost:1/0")
    body = (await api_client.get("/api/market")).json()
    assert body["source"] == "db"
    assert {q["symbol"] for q in body["quotes"]} == {"vang_sjc", "xau_vnd"}
    sjc = next(q for q in body["quotes"] if q["symbol"] == "vang_sjc")
    assert sjc["sell_price"] == 121
    assert sjc["name"] == "Vàng miếng SJC trong nước (VND/lượng)"
    assert body["spread_sjc_world"] == 21


async def test_history_buckets_7d(api_client, seed_prices):
    body = (await api_client.get("/api/market/vang_sjc/history?range=7d")).json()
    assert body["symbol"] == "vang_sjc"
    assert body["range"] == "7d"
    assert len(body["points"]) >= 1
    ts = [p["t"] for p in body["points"]]
    assert ts == sorted(ts)


async def test_history_1d_raw_points(api_client, seed_prices):
    body = (await api_client.get("/api/market/vang_sjc/history?range=1d")).json()
    assert [p["sell"] for p in body["points"]] == [120, 121]


async def test_history_default_range_is_7d(api_client, seed_prices):
    assert (await api_client.get("/api/market/vang_sjc/history")).json()["range"] == "7d"


async def test_history_empty_symbol(api_client):
    body = (await api_client.get("/api/market/btc_vnd/history?range=30d")).json()
    assert body["points"] == []


async def test_history_unknown_symbol_404(api_client):
    assert (await api_client.get("/api/market/abc/history")).status_code == 404


async def test_history_bad_range_422(api_client):
    assert (await api_client.get("/api/market/vang_sjc/history?range=2y")).status_code == 422
