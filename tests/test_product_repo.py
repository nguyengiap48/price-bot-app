from datetime import datetime, timedelta, timezone

from app.products import repo
from app.shops import parse_product_url
from app.shops.base import ProductSnapshot

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
P1 = parse_product_url("https://tiki.vn/p-p1.html")
P2 = parse_product_url("https://tiki.vn/p-p2.html")
P3 = parse_product_url("https://cellphones.com.vn/a.html")


def snap(price, in_stock=True):
    return ProductSnapshot("Máy A", price, None, in_stock, "img", None)


async def _new(pool, parsed=P1, now=NOW):
    row, _ = await repo.upsert_product(pool, parsed, now)
    return row["id"]


async def test_upsert_creates_pending_then_reuses(db_pool):
    row, created = await repo.upsert_product(db_pool, P1, NOW)
    assert created and row["status"] == "pending" and row["next_check_at"] == NOW and row["last_viewed_at"] == NOW
    again, created2 = await repo.upsert_product(db_pool, P1, NOW + timedelta(hours=1))
    assert not created2 and again["id"] == row["id"]
    assert again["last_viewed_at"] == NOW + timedelta(hours=1)
    assert again["next_check_at"] == NOW


async def test_upsert_existing_stopped_product_resumes(db_pool):
    pid = await _new(db_pool)
    await db_pool.execute("UPDATE products SET next_check_at = NULL WHERE id = $1", pid)
    row, _ = await repo.upsert_product(db_pool, P1, NOW + timedelta(days=9))
    assert row["next_check_at"] == NOW + timedelta(days=9)


async def test_record_success_writes_price_only_on_change_or_daily(db_pool):
    pid = await _new(db_pool)
    nxt = NOW + timedelta(hours=24)
    assert await repo.record_success(db_pool, pid, snap(100), NOW, nxt) is True
    assert await repo.record_success(db_pool, pid, snap(100), NOW + timedelta(hours=1), nxt) is False
    assert await repo.record_success(db_pool, pid, snap(90), NOW + timedelta(hours=2), nxt) is True
    assert await repo.record_success(db_pool, pid, snap(90), NOW + timedelta(hours=26), nxt) is True
    assert await repo.record_success(db_pool, pid, snap(90, in_stock=False), NOW + timedelta(hours=27), nxt) is True
    assert await db_pool.fetchval("SELECT count(*) FROM product_prices") == 4
    row = await repo.get_product(db_pool, pid)
    assert (row["status"], row["current_price"], row["in_stock"], row["title"]) == ("active", 90, False, "Máy A")
    assert row["next_check_at"] == nxt


async def test_five_failures_mark_broken(db_pool):
    pid = await _new(db_pool)
    for i in range(4):
        assert await repo.record_failure(db_pool, pid, "parse_error", NOW) == "pending"
    assert await repo.record_failure(db_pool, pid, "parse_error", NOW) == "broken"
    row = await repo.get_product(db_pool, pid)
    assert row["fail_count"] == 5 and row["next_check_at"] == NOW + timedelta(hours=24)


async def test_repeated_not_found_marks_unavailable(db_pool):
    pid = await _new(db_pool)
    assert await repo.record_failure(db_pool, pid, "not_found", NOW) == "pending"
    assert await repo.record_failure(db_pool, pid, "not_found", NOW) == "unavailable"


async def test_success_after_broken_resets(db_pool):
    pid = await _new(db_pool)
    for _ in range(5):
        await repo.record_failure(db_pool, pid, "transient", NOW)
    await repo.record_success(db_pool, pid, snap(100), NOW, None)
    row = await repo.get_product(db_pool, pid)
    assert (row["status"], row["fail_count"], row["last_error"]) == ("active", 0, None)


async def test_claim_due_products_leases_and_skips_future(db_pool):
    a = await _new(db_pool, P1, NOW - timedelta(minutes=1))
    b = await _new(db_pool, P2, NOW)
    await repo.defer_product(db_pool, b, NOW + timedelta(hours=1))
    async with db_pool.acquire() as conn:
        assert await repo.claim_due_products(conn, NOW) == [a]
        assert await repo.claim_due_products(conn, NOW) == []
    assert (await repo.get_product(db_pool, a))["next_check_at"] == NOW + timedelta(hours=1)


async def test_product_stats_windows(db_pool):
    pid = await _new(db_pool)
    await db_pool.executemany(
        "INSERT INTO product_prices (product_id, price, recorded_at) VALUES ($1, $2, $3)",
        [(pid, 100, NOW - timedelta(days=40)), (pid, 90, NOW - timedelta(days=10)), (pid, 95, NOW - timedelta(days=1))],
    )
    assert await repo.product_stats(db_pool, pid, NOW) == {"min_30d": 90, "max_30d": 95, "min_90d": 90, "max_90d": 100}
    hist = await repo.product_history(db_pool, pid, NOW - timedelta(days=30))
    assert [r["price"] for r in hist] == [90, 95]
    assert len(await repo.product_history(db_pool, pid, None)) == 3


async def test_reset_broken_only_targets_shop(db_pool):
    t_broken, t_ok, c_broken = await _new(db_pool, P1), await _new(db_pool, P2), await _new(db_pool, P3)
    await db_pool.execute("UPDATE products SET status = 'broken', fail_count = 5, next_check_at = $2 WHERE id = ANY($1)",
                          [t_broken, c_broken], NOW + timedelta(days=1))
    assert await repo.reset_broken(db_pool, "tiki", NOW) == 1
    rows = {r["id"]: r for r in await db_pool.fetch("SELECT id, fail_count, next_check_at FROM products")}
    assert (rows[t_broken]["fail_count"], rows[t_broken]["next_check_at"]) == (0, NOW)
    assert rows[c_broken]["fail_count"] == 5
    assert rows[t_ok]["fail_count"] == 0
