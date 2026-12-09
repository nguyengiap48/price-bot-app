import redis.asyncio as aioredis


async def test_healthz(api_client):
    r = await api_client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_readyz_ok(api_client):
    r = await api_client.get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


async def test_readyz_fails_when_redis_down(api_client, app_obj):
    await app_obj.state.redis.aclose()
    app_obj.state.redis = aioredis.from_url("redis://localhost:1/0")
    r = await api_client.get("/readyz")
    assert r.status_code == 503
    body = r.json()
    assert body["status"] == "fail"
    assert body["checks"] == {"db": True, "redis": False}


async def test_metrics_exposed(api_client):
    await api_client.get("/healthz")
    r = await api_client.get("/metrics")
    assert r.status_code == 200
    assert "http_request" in r.text
