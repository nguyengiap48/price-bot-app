from datetime import datetime, timedelta, timezone

import httpx

from app.api.main import create_app
from app.config import settings
from app.db_migrations import upgrade_to_head
from app.queue.streams import STREAM_CRAWL

TIKI = "https://tiki.vn/apple-iphone-17-pro-p278628812.html?spid=278630772&utm_source=fb"


async def test_add_product_creates_pending_and_enqueues(api_client, app_obj):
    r = await api_client.post("/api/products", json={"url": TIKI})
    assert r.status_code == 201
    body = r.json()
    assert (body["shop"], body["status"], body["url"]) == (
        "tiki", "pending", "https://tiki.vn/product-p278628812.html?spid=278630772")
    [(_, fields)] = await app_obj.state.queue.xrange(STREAM_CRAWL)
    assert (fields["product_id"], fields["reason"]) == (str(body["id"]), "new")
    # Final review #3a: đã có job trong hàng đợi thì scheduler không nhặt lại ngay
    nxt = await app_obj.state.pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", body["id"])
    assert nxt > datetime.now(timezone.utc) + timedelta(minutes=50)


async def test_add_same_product_twice_returns_same_id_and_enqueues_once(api_client, app_obj):
    a = (await api_client.post("/api/products", json={"url": TIKI})).json()
    r = await api_client.post("/api/products", json={"url": "https://www.tiki.vn/product-p278628812.html?itm=1&spid=278630772"})
    assert r.status_code == 200 and r.json()["id"] == a["id"]
    assert await app_obj.state.queue.xlen(STREAM_CRAWL) == 1


async def test_add_unsupported_url(api_client):
    r = await api_client.post("/api/products", json={"url": "https://www.lazada.vn/products/x-i1.html"})
    assert r.status_code == 422 and r.json()["detail"].startswith("Link chưa được hỗ trợ")
    assert "Shopee" in r.json()["detail"]


async def test_add_shopee_short_link_unresolved(api_client, app_obj):
    from app.shops import SHORT_LINK_MSG
    old = app_obj.state.http
    app_obj.state.http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(403)), follow_redirects=True)
    try:
        r = await api_client.post("/api/products", json={"url": "https://s.shopee.vn/AbC123"})
    finally:
        await app_obj.state.http.aclose()
        app_obj.state.http = old
    assert r.status_code == 422 and r.json()["detail"] == SHORT_LINK_MSG


async def test_add_empty_url_rejected(api_client):
    assert (await api_client.post("/api/products", json={"url": ""})).status_code == 422


async def test_add_product_rate_limited(api_client, monkeypatch):
    monkeypatch.setattr(settings, "PRODUCT_ADD_LIMIT", 2)
    codes = [(await api_client.post("/api/products", json={"url": TIKI})).status_code for _ in range(3)]
    assert codes == [201, 200, 429]


async def test_add_product_when_queue_down(fresh_db_url, redis_url):
    upgrade_to_head(fresh_db_url)
    app = create_app(fresh_db_url, redis_url, queue_url="redis://127.0.0.1:1/0")
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/api/products", json={"url": TIKI})
        assert r.status_code == 201
        row = await app.state.pool.fetchrow("SELECT status, next_check_at FROM products")
        assert row["status"] == "pending" and row["next_check_at"] <= datetime.now(timezone.utc)


async def _seed_history(app_obj, product_id):
    now = datetime.now(timezone.utc)
    async with app_obj.state.pool.acquire() as conn:
        await conn.executemany(
            "INSERT INTO product_prices (product_id, price, recorded_at) VALUES ($1, $2, $3)",
            [(product_id, 100, now - timedelta(days=40)), (product_id, 90, now - timedelta(days=10)),
             (product_id, 95, now - timedelta(days=1))],
        )
        await conn.execute("UPDATE products SET last_viewed_at = $2, next_check_at = NULL WHERE id = $1",
                           product_id, now - timedelta(days=30))
    return now


async def test_get_product_detail_stats_and_marks_viewed(api_client, app_obj):
    pid = (await api_client.post("/api/products", json={"url": TIKI})).json()["id"]
    before = await _seed_history(app_obj, pid)
    r = await api_client.get(f"/api/products/{pid}")
    assert r.status_code == 200
    assert r.json()["stats"] == {"min_30d": 90, "max_30d": 95, "min_90d": 90, "max_90d": 100}
    assert r.json()["pre_voucher_price"] is None and r.json()["voucher_info"] is None
    row = await app_obj.state.pool.fetchrow("SELECT last_viewed_at, next_check_at FROM products WHERE id = $1", pid)
    assert row["last_viewed_at"] >= before and row["next_check_at"] is not None


async def test_get_missing_product_404(api_client):
    r = await api_client.get("/api/products/999")
    assert r.status_code == 404 and r.json()["detail"] == "Không tìm thấy sản phẩm"


async def test_history_ranges(api_client, app_obj):
    pid = (await api_client.post("/api/products", json={"url": TIKI})).json()["id"]
    await _seed_history(app_obj, pid)
    r = await api_client.get(f"/api/products/{pid}/history?range=30d")
    assert r.status_code == 200 and [p["price"] for p in r.json()["points"]] == [90, 95]
    assert len((await api_client.get(f"/api/products/{pid}/history?range=all")).json()["points"]) == 3
    assert (await api_client.get(f"/api/products/{pid}/history?range=1d")).status_code == 422
    assert (await api_client.get("/api/products/999/history")).status_code == 404


async def test_detail_label_insufficient_for_new_product(api_client, app_obj):
    pid = (await api_client.post("/api/products", json={"url": TIKI})).json()["id"]
    async with app_obj.state.pool.acquire() as conn:
        await conn.execute("INSERT INTO product_prices (product_id, price, recorded_at) VALUES ($1, 100, now())", pid)
        await conn.execute("UPDATE products SET current_price = 100, status = 'active' WHERE id = $1", pid)
    assert (await api_client.get(f"/api/products/{pid}")).json()["price_label"] == "insufficient_data"


async def test_detail_label_good_with_old_history(api_client, app_obj):
    pid = (await api_client.post("/api/products", json={"url": TIKI})).json()["id"]
    now = datetime.now(timezone.utc)
    async with app_obj.state.pool.acquire() as conn:
        await conn.executemany(
            "INSERT INTO product_prices (product_id, price, recorded_at) VALUES ($1, $2, $3)",
            [(pid, 110, now - timedelta(days=20)), (pid, 100, now - timedelta(hours=1))],
        )
        await conn.execute("UPDATE products SET current_price = 100, status = 'active' WHERE id = $1", pid)
    assert (await api_client.get(f"/api/products/{pid}")).json()["price_label"] == "good"


async def test_detail_label_null_price(api_client, app_obj):
    pid = (await api_client.post("/api/products", json={"url": TIKI})).json()["id"]
    await _seed_history(app_obj, pid)
    assert (await api_client.get(f"/api/products/{pid}")).json()["price_label"] == "insufficient_data"


async def test_top_drops_route_not_shadowed(api_client, app_obj):
    pid = (await api_client.post("/api/products", json={"url": TIKI})).json()["id"]
    now = datetime.now(timezone.utc)
    async with app_obj.state.pool.acquire() as conn:
        await conn.executemany("INSERT INTO product_prices (product_id, price, recorded_at) VALUES ($1, $2, $3)",
                               [(pid, 200, now - timedelta(hours=30)), (pid, 150, now - timedelta(hours=1))])
        await conn.execute("UPDATE products SET current_price = 150, in_stock = TRUE, status = 'active' "
                           "WHERE id = $1", pid)
    r = await api_client.get("/api/products/top-drops")
    assert r.status_code == 200
    [item] = r.json()
    assert (item["product"]["id"], item["previous_price"], item["drop_percent"]) == (pid, 200, 25.0)


async def test_top_drops_limit_validation(api_client):
    assert (await api_client.get("/api/products/top-drops?limit=0")).status_code == 422
    assert (await api_client.get("/api/products/top-drops?limit=21")).status_code == 422


async def test_add_shopee_product_not_enqueued(api_client, app_obj):
    r = await api_client.post("/api/products", json={"url": "https://shopee.vn/Tai-nghe-i.1541796848.52157713787"})
    assert r.status_code == 201 and r.json()["shop"] == "shopee"
    assert await app_obj.state.queue.xlen(STREAM_CRAWL) == 0
    nxt = await app_obj.state.pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", r.json()["id"])
    assert nxt <= datetime.now(timezone.utc)


async def test_product_out_includes_voucher_fields(api_client, app_obj):
    pid = (await api_client.post("/api/products", json={"url": "https://shopee.vn/product/1/2"})).json()["id"]
    await app_obj.state.pool.execute(
        "UPDATE products SET current_price = 139000, pre_voucher_price = 144000, "
        "voucher_info = '{\"shop_voucher\": {\"code\": \"NV9S3432\", \"discount\": 5000}}'::jsonb WHERE id = $1", pid)
    body = (await api_client.get(f"/api/products/{pid}")).json()
    assert body["pre_voucher_price"] == 144000
    assert body["voucher_info"]["shop_voucher"]["code"] == "NV9S3432"
