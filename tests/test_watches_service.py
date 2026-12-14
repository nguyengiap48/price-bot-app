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


async def test_resave_while_worker_holds_product_does_not_deadlock(db_pool):
    # Final review I-2: worker khóa product → watch; create_watch phải khóa theo cùng thứ tự
    from app.watches.repo import active_watchers

    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1)")
    [pid] = await _products(db_pool, 1)
    await create_watch(db_pool, 1, pid, 100, False, NOW, LIMIT)
    async with db_pool.acquire() as worker:
        tx = worker.transaction()
        await tx.start()
        await worker.execute("SELECT 1 FROM products WHERE id = $1 FOR UPDATE", pid)
        resave = asyncio.create_task(create_watch(db_pool, 1, pid, 90, True, NOW, LIMIT))
        await asyncio.sleep(0.3)
        await asyncio.wait_for(active_watchers(worker, pid), 5)
        await tx.commit()
    watch, _, _ = await asyncio.wait_for(resave, 5)
    assert watch["target_price"] == 90
