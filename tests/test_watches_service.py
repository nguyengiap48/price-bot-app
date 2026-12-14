import asyncio
from datetime import datetime, timezone

import pytest

from app.watches.service import ProductNotFound, WatchLimitReached, create_watch

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
LIMIT = 3


async def _products(pool, n):
    return [await pool.fetchval(
        "INSERT INTO products (shop, external_id, canonical_url, status) VALUES ('tiki', $1, $2, 'active') RETURNING id",
        str(i), f"https://tiki.vn/product-p{i}.html") for i in range(n)]


async def test_parallel_creates_cannot_exceed_limit(db_pool):
    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1)")
    pids = await _products(db_pool, LIMIT - 1 + 5)
    for pid in pids[:LIMIT - 1]:
        await create_watch(db_pool, 1, pid, 100, False, NOW, LIMIT)
    results = await asyncio.gather(
        *(create_watch(db_pool, 1, pid, 100, False, NOW, LIMIT) for pid in pids[LIMIT - 1:]),
        return_exceptions=True,
    )
    assert sum(not isinstance(r, Exception) for r in results) == 1
    assert all(isinstance(r, WatchLimitReached) for r in results if isinstance(r, Exception))
    assert await db_pool.fetchval("SELECT count(*) FROM watches WHERE chat_id = 1 AND is_active") == LIMIT


async def test_create_unknown_product_raises(db_pool):
    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1)")
    with pytest.raises(ProductNotFound):
        await create_watch(db_pool, 1, 999, 100, False, NOW, LIMIT)


async def test_create_returns_watch_product_created(db_pool):
    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1)")
    [pid] = await _products(db_pool, 1)
    watch, product, created = await create_watch(db_pool, 1, pid, None, True, NOW, LIMIT)
    assert created and product["id"] == pid and watch["notify_any_drop"]
    _, _, created2 = await create_watch(db_pool, 1, pid, 50, False, NOW, LIMIT)
    assert not created2
