from datetime import datetime, timedelta, timezone

import pytest

from app.config import settings
from app.shopee.budget import vn_today

AUTH = {"Authorization": "Bearer t0k"}
DATA = {"title": "Tai nghe X87", "price": 139000, "pre_voucher_price": 144000, "list_price": 200000,
        "in_stock": True, "image_url": "https://down-vn.img.susercontent.com/file/abc",
        "voucher_info": {"shop_voucher": {"code": "NV9S3432", "discount": 5000}, "platform_voucher": None}}


@pytest.fixture(autouse=True)
def agent_on(monkeypatch):
    monkeypatch.setattr(settings, "AGENT_TOKEN", "t0k")
    monkeypatch.setattr(settings, "ADMIN_CHAT_ID", 99)


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _shopee(pool, item: str, *, due_minutes_ago: int = 5, price: int | None = 150000) -> int:
    return await pool.fetchval(
        "INSERT INTO products (shop, external_id, canonical_url, status, current_price, next_check_at) "
        "VALUES ('shopee', $1, 'https://shopee.vn/product/' || replace($1, '.', '/'), 'active', $2, $3) RETURNING id",
        item, price, _now() - timedelta(minutes=due_minutes_ago))


async def _watch(pool, chat_id: int, product_id: int, target: int | None = None) -> None:
    await pool.execute("INSERT INTO users (chat_id) VALUES ($1) ON CONFLICT DO NOTHING", chat_id)
    await pool.execute(
        "INSERT INTO watches (chat_id, product_id, target_price, notify_any_drop) VALUES ($1, $2, $3, $4)",
        chat_id, product_id, target, target is None)


async def _ok(client) -> None:
    assert (await client.post("/api/agent/heartbeat", json={"version": "1", "status": "ok"}, headers=AUTH)).status_code == 200


async def _claim(client) -> dict | None:
    r = await client.post("/api/agent/jobs/claim", headers=AUTH)
    assert r.status_code == 200
    return r.json()["job"]


async def _allow_next_claim(pool) -> None:
    await pool.execute("UPDATE agent_heartbeats SET last_claim_at = $1", _now() - timedelta(seconds=21))


async def test_agent_auth(api_client, monkeypatch):
    routes = [("/api/agent/heartbeat", {"version": "1", "status": "ok"}), ("/api/agent/jobs/claim", None),
              ("/api/agent/jobs/result", {"job_id": "x", "ok": False, "error": "parse_error"})]
    for path, body in routes:
        assert (await api_client.post(path, json=body)).status_code == 401
        assert (await api_client.post(path, json=body, headers={"Authorization": "Bearer nope"})).status_code == 401
    assert (await api_client.post(routes[0][0], json=routes[0][1], headers=AUTH)).status_code == 200
    monkeypatch.setattr(settings, "AGENT_TOKEN", "")
    for path, body in routes:
        assert (await api_client.post(path, json=body, headers={"Authorization": "Bearer x"})).status_code == 404


async def test_heartbeat_updates_row_and_notifies_admin_once(api_client, app_obj):
    queue, pool = app_obj.state.queue, app_obj.state.pool
    r = await api_client.post("/api/agent/heartbeat", json={"version": "0.1.0", "status": "ok"}, headers=AUTH)
    assert r.json() == {"min_page_gap_seconds": 20, "pages_left_today": 400}
    for _ in range(2):
        await api_client.post("/api/agent/heartbeat", json={"version": "0.1.0", "status": "captcha"}, headers=AUTH)
    msgs = await queue.xrange("notify:telegram")
    assert len(msgs) == 1
    text = msgs[0][1]["text"]
    assert msgs[0][1]["chat_id"] == "99" and "captcha" in text and "bấm Tiếp tục trong extension" in text
    row = await pool.fetchrow("SELECT status, version, last_seen_at FROM agent_heartbeats")
    assert (row["status"], row["version"]) == ("captcha", "0.1.0") and row["last_seen_at"] is not None
    await api_client.post("/api/agent/heartbeat", json={"version": "0.1.0", "status": "ok"}, headers=AUTH)
    await api_client.post("/api/agent/heartbeat", json={"version": "0.1.0", "status": "needs_login"}, headers=AUTH)
    assert await queue.xlen("notify:telegram") == 2


async def test_claim_returns_watched_shopee_first(api_client, app_obj):
    pool = app_obj.state.pool
    a = await _shopee(pool, "1.11", due_minutes_ago=5)
    await _shopee(pool, "1.22", due_minutes_ago=60)          # chỉ xem, đến hạn sớm hơn
    c = await _shopee(pool, "1.33", due_minutes_ago=1)
    await pool.execute("INSERT INTO products (shop, external_id, canonical_url, next_check_at) "
                       "VALUES ('tiki', '9', 'https://tiki.vn/product-p9.html', $1)", _now() - timedelta(hours=1))
    await _watch(pool, 1, a, 100000)
    await _watch(pool, 1, c, 100000)
    await _ok(api_client)
    job = await _claim(api_client)
    assert (job["kind"], job["product_id"], job["item_id"]) == ("product", a, "11")
    assert job["url"] == "https://shopee.vn/product/1/11"
    nxt = await pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", a)
    assert nxt > _now() + timedelta(minutes=55)


async def test_claim_respects_min_gap_and_lease(api_client, app_obj):
    pool = app_obj.state.pool
    a = await _shopee(pool, "1.11", due_minutes_ago=10)
    b = await _shopee(pool, "1.22", due_minutes_ago=5)
    await _ok(api_client)
    assert (await _claim(api_client))["product_id"] == a
    assert await _claim(api_client) is None                    # chưa đủ 20 giây
    await _allow_next_claim(pool)
    assert (await _claim(api_client))["product_id"] == b        # a đang trong lease


async def test_claim_refuses_when_budget_spent_or_not_ok(api_client, app_obj):
    pool = app_obj.state.pool
    await _shopee(pool, "1.11")
    await _ok(api_client)
    await pool.execute("UPDATE agent_heartbeats SET pages_today = 400, pages_day = $1", vn_today(_now()))
    assert await _claim(api_client) is None
    await pool.execute("UPDATE agent_heartbeats SET pages_day = $1", vn_today(_now()) - timedelta(days=1))
    await pool.execute("UPDATE agent_heartbeats SET status = 'captcha'")
    assert await _claim(api_client) is None
    await _ok(api_client)
    assert await _claim(api_client) is not None                 # ngày mới: đếm lại từ 0


async def test_result_ok_records_price_and_alerts(api_client, app_obj):
    pool, queue = app_obj.state.pool, app_obj.state.queue
    pid = await _shopee(pool, "1.11", price=150000)
    await _watch(pool, 1, pid, 140000)
    await _ok(api_client)
    job = await _claim(api_client)
    r = await api_client.post("/api/agent/jobs/result", json={"job_id": job["id"], "ok": True, "data": DATA}, headers=AUTH)
    assert r.status_code == 200 and r.json() == {"status": "applied"}
    row = await pool.fetchrow("SELECT current_price, pre_voucher_price, list_price, status FROM products WHERE id = $1", pid)
    assert (row["current_price"], row["pre_voucher_price"], row["list_price"], row["status"]) == (139000, 144000, 200000, "active")
    assert await queue.xlen("notify:telegram") == 1
    assert await pool.fetchval("SELECT pages_today FROM agent_heartbeats") == 1


async def test_result_replay_is_idempotent(api_client, app_obj):
    pool, queue = app_obj.state.pool, app_obj.state.queue
    pid = await _shopee(pool, "1.11", price=150000)
    await _watch(pool, 1, pid, 140000)
    await _ok(api_client)
    job = await _claim(api_client)
    body = {"job_id": job["id"], "ok": True, "data": DATA}
    assert (await api_client.post("/api/agent/jobs/result", json=body, headers=AUTH)).json()["status"] == "applied"
    assert (await api_client.post("/api/agent/jobs/result", json=body, headers=AUTH)).json()["status"] == "ignored"
    assert await pool.fetchval("SELECT count(*) FROM product_prices WHERE product_id = $1", pid) == 1
    assert await queue.xlen("notify:telegram") == 1


async def test_result_captcha_does_not_penalize(api_client, app_obj):
    pool, queue = app_obj.state.pool, app_obj.state.queue
    pid = await _shopee(pool, "1.11")
    await _ok(api_client)
    job = await _claim(api_client)
    r = await api_client.post("/api/agent/jobs/result",
                              json={"job_id": job["id"], "ok": False, "error": "captcha"}, headers=AUTH)
    assert r.status_code == 200
    row = await pool.fetchrow("SELECT fail_count, next_check_at FROM products WHERE id = $1", pid)
    assert row["fail_count"] == 0 and row["next_check_at"] <= _now()
    assert await pool.fetchval("SELECT status FROM agent_heartbeats") == "captcha"
    assert await queue.xlen("notify:telegram") == 1


async def test_result_not_found_uses_failure_path(api_client, app_obj):
    pool = app_obj.state.pool
    pid = await _shopee(pool, "1.11")
    await _ok(api_client)
    job = await _claim(api_client)
    await api_client.post("/api/agent/jobs/result", json={"job_id": job["id"], "ok": False, "error": "not_found"}, headers=AUTH)
    row = await pool.fetchrow("SELECT fail_count, last_error FROM products WHERE id = $1", pid)
    assert (row["fail_count"], row["last_error"]) == (1, "not_found")


async def test_result_payload_limits(api_client, app_obj):
    pool = app_obj.state.pool
    await _shopee(pool, "1.11")
    await _ok(api_client)
    job = await _claim(api_client)
    big = {"job_id": job["id"], "ok": True, "data": {**DATA, "voucher_info": {"x": "y" * 300_000}}}
    assert (await api_client.post("/api/agent/jobs/result", json=big, headers=AUTH)).status_code == 413
    zero = {"job_id": job["id"], "ok": True, "data": {**DATA, "price": 0}}
    assert (await api_client.post("/api/agent/jobs/result", json=zero, headers=AUTH)).status_code == 422
    forged = {"job_id": job["id"][:-1] + ("0" if job["id"][-1] != "0" else "1"), "ok": True, "data": DATA}
    assert (await api_client.post("/api/agent/jobs/result", json=forged, headers=AUTH)).status_code == 422
    no_data = {"job_id": job["id"], "ok": True}
    assert (await api_client.post("/api/agent/jobs/result", json=no_data, headers=AUTH)).status_code == 422


async def test_agent_results_visible_on_api_metrics(api_client, app_obj):
    # Final review I-1: counter của API phải nằm trong registry mà /metrics phục vụ
    pool = app_obj.state.pool
    await _shopee(pool, "1.700")
    await _ok(api_client)
    job = await _claim(api_client)
    r = await api_client.post("/api/agent/jobs/result", json={"job_id": job["id"], "ok": True, "data": DATA}, headers=AUTH)
    assert r.status_code == 200
    text = (await api_client.get("/metrics")).text
    assert 'product_crawl_total{result="ok",shop="shopee"} 1.0' in text


async def test_unwatched_claims_keep_budget_reserved_for_watched(api_client, app_obj, monkeypatch):
    # Final review I-3: sản phẩm chỉ xem (không ai theo dõi) không được ăn phần trang dành cho sản phẩm theo dõi
    monkeypatch.setattr(settings, "SHOPEE_DAILY_PAGE_BUDGET", 10)
    pool = app_obj.state.pool
    watched = await _shopee(pool, "1.800", due_minutes_ago=-60)  # chưa tới hạn
    await _watch(pool, 801, watched)
    unwatched = await _shopee(pool, "1.801")
    await _ok(api_client)
    await pool.execute("UPDATE agent_heartbeats SET pages_day = $1, pages_today = 9", vn_today(_now()))
    assert await _claim(api_client) is None  # 9 + phần dành cho sản phẩm theo dõi (≥ 1) chạm ngân sách
    await pool.execute("UPDATE products SET next_check_at = $1 WHERE id = $2", _now() - timedelta(minutes=1), watched)
    job = await _claim(api_client)
    assert job is not None and job["product_id"] == watched  # sản phẩm theo dõi vẫn được đọc
    await _allow_next_claim(pool)
    await pool.execute("UPDATE agent_heartbeats SET pages_today = 0")
    job = await _claim(api_client)
    assert job is not None and job["product_id"] == unwatched  # còn dư ngân sách thì vẫn đọc sản phẩm chỉ xem


async def test_product_detail_reports_agent_stale(api_client, app_obj):
    # Final review I-2: cảnh báo "máy đọc gián đoạn" dựa vào heartbeat, không dựa vào tuổi của giá
    pool = app_obj.state.pool
    pid = await _shopee(pool, "1.900")
    await pool.execute("UPDATE products SET title = 'X', last_checked_at = $1 WHERE id = $2", _now() - timedelta(hours=20), pid)
    await _ok(api_client)
    assert (await api_client.get(f"/api/products/{pid}")).json()["agent_stale"] is False
    await pool.execute("UPDATE agent_heartbeats SET last_seen_at = $1", _now() - timedelta(minutes=31))
    assert (await api_client.get(f"/api/products/{pid}")).json()["agent_stale"] is True
    await _ok(api_client)
    await pool.execute("UPDATE agent_heartbeats SET status = 'captcha'")
    assert (await api_client.get(f"/api/products/{pid}")).json()["agent_stale"] is True
    other = await pool.fetchval(
        "INSERT INTO products (shop, external_id, canonical_url, status, title) "
        "VALUES ('tiki', '9', 'https://tiki.vn/p9', 'active', 'Y') RETURNING id")
    assert (await api_client.get(f"/api/products/{other}")).json()["agent_stale"] is None
