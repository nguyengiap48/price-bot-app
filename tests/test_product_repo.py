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


async def _record(pool, product_id, snapshot, now, next_check_at):
    """Như worker: khóa dòng sản phẩm rồi ghi giá trong một transaction."""
    async with pool.acquire() as c, c.transaction():
        await c.execute("SELECT 1 FROM products WHERE id = $1 FOR UPDATE", product_id)
        return await repo.record_success_locked(c, product_id, snapshot, now, next_check_at)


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
    assert await _record(db_pool, pid, snap(100), NOW, nxt) is True
    assert await _record(db_pool, pid, snap(100), NOW + timedelta(hours=1), nxt) is False
    assert await _record(db_pool, pid, snap(90), NOW + timedelta(hours=2), nxt) is True
    assert await _record(db_pool, pid, snap(90), NOW + timedelta(hours=26), nxt) is True
    assert await _record(db_pool, pid, snap(90, in_stock=False), NOW + timedelta(hours=27), nxt) is True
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
    await _record(db_pool, pid, snap(100), NOW, None)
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


async def test_broken_unviewed_product_stops_and_resumes_on_view(db_pool):
    pid = await _new(db_pool, P1, NOW - timedelta(days=8))
    for _ in range(5):
        await repo.record_failure(db_pool, pid, "parse_error", NOW)
    assert (await repo.get_product(db_pool, pid))["next_check_at"] is None
    await repo.mark_viewed(db_pool, pid, NOW + timedelta(hours=1))
    assert (await repo.get_product(db_pool, pid))["next_check_at"] == NOW + timedelta(hours=1)


async def test_concurrent_record_success_writes_one_price(db_pool):
    # Final review #3c: hai worker ghi cùng lúc không được tạo 2 dòng lịch sử giống nhau
    import asyncio

    for i in range(10):
        row, _ = await repo.upsert_product(db_pool, parse_product_url(f"https://tiki.vn/p-p{100 + i}.html"), NOW)
        await asyncio.gather(*[_record(db_pool, row["id"], snap(100), NOW, None) for _ in range(3)])
    assert await db_pool.fetchval("SELECT count(*) FROM product_prices") == 10


async def test_shop_health_counts_recent_failures(db_pool):
    # Final review #4: tín hiệu "sàn hỏng" lấy từ Postgres (bền qua các pod worker sống ngắn)
    a, b, c = await _new(db_pool, P1), await _new(db_pool, P2), await _new(db_pool, P3)
    await _record(db_pool, a, snap(100), NOW, None)
    await repo.record_failure(db_pool, b, "parse_error", NOW)
    await repo.record_failure(db_pool, c, "not_found", NOW - timedelta(hours=1))
    assert await repo.shop_health(db_pool, NOW) == {"tiki": (2, 1), "cellphones": (1, 0)}


async def _drop_product(pool, parsed, old_price, current, *, old_at=NOW - timedelta(hours=30), in_stock=True,
                        status="active"):
    pid = await _new(pool, parsed)
    await pool.execute("INSERT INTO product_prices (product_id, price, recorded_at) VALUES ($1, $2, $3)",
                       pid, old_price, old_at)
    await pool.execute("INSERT INTO product_prices (product_id, price, recorded_at) VALUES ($1, $2, $3)",
                       pid, current, NOW - timedelta(hours=1))
    await pool.execute("UPDATE products SET current_price = $2, in_stock = $3, status = $4 WHERE id = $1",
                       pid, current, in_stock, status)
    return pid


async def test_top_drops_compares_with_price_24h_ago(db_pool):
    a = await _drop_product(db_pool, P1, 100, 80)
    await _drop_product(db_pool, P2, 100, 97)  # giảm 3% < 5%
    await _drop_product(db_pool, P3, 100, 50, old_at=NOW - timedelta(hours=2))  # chưa có giá 24h trước
    await _drop_product(db_pool, parse_product_url("https://tiki.vn/p-p4.html"), 100, 70, in_stock=False)
    await _drop_product(db_pool, parse_product_url("https://tiki.vn/p-p5.html"), 100, 70, status="broken")
    rows = await repo.top_drops(db_pool, NOW, 5.0, 8)
    assert [(r["id"], r["previous_price"], float(r["drop_percent"])) for r in rows] == [(a, 100, 20.0)]


async def test_top_drops_orders_and_limits(db_pool):
    await _drop_product(db_pool, P1, 100, 90)
    b = await _drop_product(db_pool, P2, 100, 70)
    c = await _drop_product(db_pool, P3, 100, 80)
    rows = await repo.top_drops(db_pool, NOW, 5.0, 2)
    assert [r["id"] for r in rows] == [b, c]
    assert [float(r["drop_percent"]) for r in rows] == [30.0, 20.0]


async def test_claim_due_skips_agent_shops(db_pool):
    tiki = await _new(db_pool, P1, NOW - timedelta(minutes=1))
    shopee = await _new(db_pool, parse_product_url("https://shopee.vn/product/1/2"), NOW - timedelta(minutes=1))
    async with db_pool.acquire() as conn:
        assert await repo.claim_due_products(conn, NOW) == [tiki]
    assert (await repo.get_product(db_pool, shopee))["next_check_at"] == NOW - timedelta(minutes=1)


async def test_record_success_stores_pre_voucher(db_pool):
    pid = await _new(db_pool, parse_product_url("https://shopee.vn/product/1/2"))
    voucher = {"shop_voucher": {"code": "NV9S3432", "discount": 5000}, "platform_voucher": None}
    s = ProductSnapshot("Tai nghe", 139000, 200000, True, "img", None, pre_voucher_price=144000, voucher_info=voucher)
    assert await _record(db_pool, pid, s, NOW, None) is True
    row = await repo.get_product(db_pool, pid)
    assert row["pre_voucher_price"] == 144000
    assert repo.decode_voucher_info(row["voucher_info"])["shop_voucher"]["code"] == "NV9S3432"
    assert await db_pool.fetchval(
        "SELECT pre_voucher_price FROM product_prices WHERE product_id = $1", pid) == 144000
