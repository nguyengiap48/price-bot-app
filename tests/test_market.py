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


async def test_api_starts_and_serves_from_db_when_redis_unreachable(fresh_db_url):
    import asyncio

    import httpx

    from app.api.main import create_app
    from app.db_migrations import upgrade_to_head

    upgrade_to_head(fresh_db_url)
    application = create_app(database_url=fresh_db_url, redis_url="redis://localhost:1/0")

    async def scenario():
        async with application.router.lifespan_context(application):
            async with application.state.pool.acquire() as conn:
                await conn.execute("INSERT INTO price_history (symbol, buy_price, sell_price) VALUES ('btc_vnd', 5, 5)")
            transport = httpx.ASGITransport(app=application)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return (await client.get("/api/market")).json()

    body = await asyncio.wait_for(scenario(), timeout=10)
    assert body["source"] == "db"


async def test_market_does_not_hang_when_redis_stalls(api_client, app_obj, seed_prices):
    import asyncio

    import redis.asyncio as aioredis

    from app.api.main import create_cache_client

    async def never_answer(reader, writer):
        await asyncio.sleep(3600)

    server = await asyncio.start_server(never_answer, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        app_obj.state.redis = create_cache_client(f"redis://127.0.0.1:{port}/0")
        r = await asyncio.wait_for(api_client.get("/api/market"), timeout=5)
        assert r.json()["source"] == "db"
    finally:
        await app_obj.state.redis.aclose()
        app_obj.state.redis = aioredis.from_url("redis://localhost:1/0")
        server.close()
