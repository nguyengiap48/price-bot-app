import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.watches.repo import (
    active_watchers, count_active, delete_watch, get_watch, has_active_watch, list_watches, start_watching,
    update_watch, upsert_watch,
)

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


@pytest.fixture
async def user_and_product(db_pool):
    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1), (2)")
    return await db_pool.fetchval(
        "INSERT INTO products (shop, external_id, canonical_url, status, current_price) "
        "VALUES ('tiki', '1', 'https://tiki.vn/product-p1.html', 'active', 100) RETURNING id")


async def test_upsert_rearms_and_reactivates(db_pool, user_and_product):
    pid = user_and_product
    w, created = await upsert_watch(db_pool, 1, pid, 100, False)
    assert created and w["armed"]
    await db_pool.execute("UPDATE watches SET armed = FALSE, is_active = FALSE WHERE id = $1", w["id"])
    w2, created2 = await upsert_watch(db_pool, 1, pid, 90, True)
    assert not created2 and w2["id"] == w["id"] and w2["armed"] and w2["is_active"] and w2["target_price"] == 90


async def test_update_target_rearms_and_other_user_gets_none(db_pool, user_and_product):
    w, _ = await upsert_watch(db_pool, 1, user_and_product, 100, False)
    await db_pool.execute("UPDATE watches SET armed = FALSE WHERE id = $1", w["id"])
    assert (await update_watch(db_pool, w["id"], 1, {"target_price": 80}))["armed"] is True
    assert await update_watch(db_pool, w["id"], 2, {"is_active": False}) is None
    assert await get_watch(db_pool, w["id"], 2) is None
    assert await delete_watch(db_pool, w["id"], 2) is False
    assert await delete_watch(db_pool, w["id"], 1) is True


async def test_update_pause_keeps_armed_and_resume_rearms(db_pool, user_and_product):
    w, _ = await upsert_watch(db_pool, 1, user_and_product, 100, False)
    await db_pool.execute("UPDATE watches SET armed = FALSE WHERE id = $1", w["id"])
    assert (await update_watch(db_pool, w["id"], 1, {"is_active": False}))["armed"] is False
    assert (await update_watch(db_pool, w["id"], 1, {"is_active": True}))["armed"] is True


async def test_active_watchers_skip_paused_and_unreachable(db_pool, user_and_product):
    pid = user_and_product
    await upsert_watch(db_pool, 1, pid, 100, False)
    w2, _ = await upsert_watch(db_pool, 2, pid, None, True)
    assert {r["chat_id"] for r in await active_watchers(db_pool, pid)} == {1, 2}
    await db_pool.execute("UPDATE users SET can_receive_messages = FALSE WHERE chat_id = 1")
    await update_watch(db_pool, w2["id"], 2, {"is_active": False})
    assert await active_watchers(db_pool, pid) == []
    assert await has_active_watch(db_pool, pid) is True   # user 1 vẫn theo dõi (lịch cào 2h)


async def test_list_and_count(db_pool, user_and_product):
    pid = user_and_product
    w, _ = await upsert_watch(db_pool, 1, pid, 100, False)
    [(watch, product)] = await list_watches(db_pool, 1)
    assert watch["id"] == w["id"] and product["id"] == pid and product["current_price"] == 100
    assert await count_active(db_pool, 1) == 1
    assert await count_active(db_pool, 1, exclude_product_id=pid) == 0
    assert await list_watches(db_pool, 2) == []


async def test_start_watching_pulls_next_check_forward(db_pool, user_and_product):
    pid = user_and_product
    await db_pool.execute("UPDATE products SET next_check_at = NULL WHERE id = $1", pid)
    await start_watching(db_pool, pid, NOW)
    assert await db_pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", pid) == NOW
    await db_pool.execute("UPDATE products SET next_check_at = $2 WHERE id = $1", pid, NOW + timedelta(hours=20))
    await start_watching(db_pool, pid, NOW)
    assert await db_pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", pid) == NOW + timedelta(hours=2)


async def test_upsert_keeps_disarmed_when_target_unchanged(db_pool, user_and_product):
    # Final review: lưu lại từ trang sản phẩm (chỉ bật "báo khi giảm") không được báo lại ngưỡng đã báo
    pid = user_and_product
    w, _ = await upsert_watch(db_pool, 1, pid, 100, False)
    await db_pool.execute("UPDATE watches SET armed = FALSE WHERE id = $1", w["id"])
    assert (await upsert_watch(db_pool, 1, pid, 100, True))[0]["armed"] is False
    assert (await upsert_watch(db_pool, 1, pid, 90, True))[0]["armed"] is True


async def test_active_watchers_locks_rows_until_commit(db_pool, user_and_product):
    # Lỗi nhỏ GĐ3: PATCH chen giữa lúc worker xét watcher không được ghi đè/bị ghi đè
    pid = user_and_product
    w, _ = await upsert_watch(db_pool, 1, pid, 100, False)
    async with db_pool.acquire() as conn:
        tx = conn.transaction()
        await tx.start()
        await active_watchers(conn, pid)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(update_watch(db_pool, w["id"], 1, {"target_price": 1}), 0.5)
        await tx.commit()
    updated = await update_watch(db_pool, w["id"], 1, {"target_price": 2})
    assert updated["target_price"] == 2
