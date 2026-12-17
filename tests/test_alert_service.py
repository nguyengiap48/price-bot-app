from datetime import datetime, timedelta, timezone

import pytest
import redis.asyncio as aioredis

from app.alerts.service import record_crawl_failure, record_crawl_success
from app.queue import create_queue_client
from app.shops.base import ProductSnapshot
from app.watches.repo import upsert_watch

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
H = timedelta(hours=1)


def snap(price: int, in_stock: bool = True) -> ProductSnapshot:
    return ProductSnapshot("A", price, None, in_stock, None)


@pytest.fixture
async def pid(db_pool):
    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1), (2)")
    return await db_pool.fetchval(
        "INSERT INTO products (shop, external_id, canonical_url, status, current_price, last_viewed_at) "
        "VALUES ('tiki', '1', 'https://tiki.vn/product-p1.html', 'active', 100, $1) RETURNING id", NOW)


async def test_price_staying_below_target_notifies_once(db_pool, queue, pid):
    await upsert_watch(db_pool, 1, pid, 90, False)
    assert [n.kind for n in await record_crawl_success(db_pool, queue, pid, snap(85), NOW)] == ["target"]
    assert await record_crawl_success(db_pool, queue, pid, snap(85), NOW + H) == []
    assert await record_crawl_success(db_pool, queue, pid, snap(80), NOW + 2 * H) == []
    assert await record_crawl_success(db_pool, queue, pid, snap(95), NOW + 3 * H) == []   # bật lại
    assert [n.kind for n in await record_crawl_success(db_pool, queue, pid, snap(89), NOW + 4 * H)] == ["target"]
    assert await queue.xlen("notify:telegram") == 2
    assert await db_pool.fetchval("SELECT last_notified_at FROM watches WHERE product_id = $1", pid) == NOW + 4 * H


async def test_drop_watch_compares_with_previous_price(db_pool, queue, pid):
    await upsert_watch(db_pool, 2, pid, None, True)
    [n] = await record_crawl_success(db_pool, queue, pid, snap(98), NOW)
    assert n.chat_id == 2 and n.kind == "drop" and "Giá giảm 2%" in n.text


async def test_out_of_stock_does_not_notify(db_pool, queue, pid):
    await upsert_watch(db_pool, 1, pid, 90, False)
    assert await record_crawl_success(db_pool, queue, pid, snap(50, in_stock=False), NOW) == []


async def test_watched_product_rechecked_in_two_hours(db_pool, queue, pid):
    await upsert_watch(db_pool, 1, pid, 50, False)
    await record_crawl_success(db_pool, queue, pid, snap(100), NOW, rng=lambda: 0.5)
    assert await db_pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", pid) == NOW + timedelta(hours=2)


async def test_queue_down_rolls_back_and_keeps_alert(db_pool, queue, pid):
    await upsert_watch(db_pool, 1, pid, 90, False)
    dead = create_queue_client("redis://127.0.0.1:1/0")
    try:
        with pytest.raises((aioredis.ConnectionError, aioredis.TimeoutError)):  # Windows: timeout
            await record_crawl_success(db_pool, dead, pid, snap(85), NOW)
    finally:
        await dead.aclose()
    assert await db_pool.fetchval("SELECT current_price FROM products WHERE id = $1", pid) == 100
    assert await db_pool.fetchval("SELECT armed FROM watches WHERE product_id = $1", pid) is True
    assert [n.kind for n in await record_crawl_success(db_pool, queue, pid, snap(85), NOW)] == ["target"]


async def test_missing_product_returns_nothing(db_pool, queue):
    assert await record_crawl_success(db_pool, queue, 999999, snap(1), NOW) == []


async def test_broken_transition_notifies_once(db_pool, queue, pid):
    await upsert_watch(db_pool, 1, pid, 90, False)
    statuses = [await record_crawl_failure(db_pool, queue, pid, "parse_error", NOW + i * H) for i in range(6)]
    assert statuses[3] == "active" and statuses[4] == "broken" and statuses[5] == "broken"
    kinds = [f["kind"] for _, f in await queue.xrange("notify:telegram")]
    assert kinds == ["broken"]
    # có watch: broken vẫn thử lại sau 24h dù không ai xem trong 7 ngày
    await db_pool.execute("UPDATE products SET last_viewed_at = $2 WHERE id = $1", pid, NOW - timedelta(days=30))
    await record_crawl_failure(db_pool, queue, pid, "parse_error", NOW + 7 * H)
    assert await db_pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", pid) == NOW + 7 * H + timedelta(hours=24)


async def test_shopee_success_uses_shopee_interval(db_pool, queue, pid):
    shopee = await db_pool.fetchval(
        "INSERT INTO products (shop, external_id, canonical_url, status, current_price, last_viewed_at) "
        "VALUES ('shopee', '1.2', 'https://shopee.vn/product/1/2', 'active', 100, $1) RETURNING id", NOW)
    await upsert_watch(db_pool, 1, shopee, 50, False)
    await upsert_watch(db_pool, 1, pid, 50, False)
    await record_crawl_success(db_pool, queue, shopee, snap(99), NOW, rng=lambda: 0.5)
    await record_crawl_success(db_pool, queue, pid, snap(99), NOW, rng=lambda: 0.5)
    nxt = {r["shop"]: r["next_check_at"] for r in await db_pool.fetch("SELECT shop, next_check_at FROM products")}
    assert nxt["shopee"] - NOW == timedelta(hours=3)
    assert nxt["tiki"] - NOW == timedelta(hours=2)
