"""Truy vấn Postgres cho sản phẩm và lịch sử giá.

Các hàm một câu lệnh nhận asyncpg Connection hoặc Pool (cùng API fetch/execute).
`claim_due_products` cần Connection vì mở transaction.
"""
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

import asyncpg

from app.products.schedule import BROKEN_AFTER, UNAVAILABLE_AFTER_NOT_FOUND, next_check_after_failure
from app.shops import AGENT_SHOPS
from app.shops.base import ParsedUrl, ProductSnapshot

PRICE_REFRESH_AFTER = timedelta(hours=24)  # ghi lại giá dù không đổi để biểu đồ liền mạch

Executor = asyncpg.Connection | asyncpg.Pool
SHOP_HEALTH_WINDOW = timedelta(hours=6)
DROP_24H_MIN_PERCENT = 5.0  # "Giảm giá mạnh 24h": giảm ít nhất 5% so với giá 24 giờ trước
CLAIM_LEASE = timedelta(hours=1)  # job đã đẩy mà chưa cào xong sau 1 giờ thì scheduler đẩy lại


@asynccontextmanager
async def _connection(conn: Executor) -> AsyncIterator[asyncpg.Connection]:
    if isinstance(conn, asyncpg.Pool):
        async with conn.acquire() as c:
            yield c
    else:
        yield conn


def decode_voucher_info(value: object) -> dict | None:
    """Cột JSONB đọc ra chuỗi (pool không đăng ký codec json)."""
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    decoded = json.loads(value)
    return decoded if isinstance(decoded, dict) else None


async def upsert_product(conn: Executor, parsed: ParsedUrl, now: datetime) -> tuple[asyncpg.Record, bool]:
    row = await conn.fetchrow(
        """
        INSERT INTO products (shop, external_id, variant_id, canonical_url, status, next_check_at, last_viewed_at)
        VALUES ($1, $2, $3, $4, 'pending', $5, $5)
        ON CONFLICT (shop, external_id, variant_id) DO UPDATE
            SET last_viewed_at = EXCLUDED.last_viewed_at,
                next_check_at = COALESCE(products.next_check_at, EXCLUDED.last_viewed_at)
        RETURNING *, (xmax = 0) AS created
        """,
        parsed.shop, parsed.external_id, parsed.variant_id, parsed.canonical_url, now,
    )
    return row, bool(row["created"])


async def get_product(conn: Executor, product_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow("SELECT * FROM products WHERE id = $1", product_id)


async def mark_viewed(conn: Executor, product_id: int, now: datetime) -> None:
    """Có người xem: tiếp tục cào nếu trước đó đã dừng vì không ai quan tâm."""
    await conn.execute(
        "UPDATE products SET last_viewed_at = $2, next_check_at = COALESCE(next_check_at, $2) WHERE id = $1",
        product_id, now,
    )


async def product_stats(conn: Executor, product_id: int, now: datetime) -> dict[str, int | None]:
    row = await conn.fetchrow(
        """
        SELECT MIN(price) FILTER (WHERE recorded_at >= $2::timestamptz - INTERVAL '30 days') AS min_30d,
               MAX(price) FILTER (WHERE recorded_at >= $2::timestamptz - INTERVAL '30 days') AS max_30d,
               MIN(price) FILTER (WHERE recorded_at >= $2::timestamptz - INTERVAL '90 days') AS min_90d,
               MAX(price) FILTER (WHERE recorded_at >= $2::timestamptz - INTERVAL '90 days') AS max_90d
        FROM product_prices WHERE product_id = $1
        """,
        product_id, now,
    )
    return dict(row)


async def label_inputs(conn: Executor, product_id: int, now: datetime) -> tuple[datetime | None, list[int]]:
    """Dữ liệu cho nhãn giá: thời điểm dòng giá đầu tiên và giá 30 ngày (kèm giá mốc ngay trước cửa sổ)."""
    first = await conn.fetchval("SELECT MIN(recorded_at) FROM product_prices WHERE product_id = $1", product_id)
    rows = await conn.fetch(
        """
        (SELECT price, recorded_at FROM product_prices
         WHERE product_id = $1 AND recorded_at < $2::timestamptz - INTERVAL '30 days'
         ORDER BY recorded_at DESC LIMIT 1)
        UNION ALL
        (SELECT price, recorded_at FROM product_prices
         WHERE product_id = $1 AND recorded_at >= $2::timestamptz - INTERVAL '30 days')
        ORDER BY recorded_at
        """,
        product_id, now,
    )
    return first, [r["price"] for r in rows]


async def top_drops(conn: Executor, now: datetime, min_percent: float, limit: int) -> list[asyncpg.Record]:
    """Sản phẩm giảm giá mạnh nhất so với giá đang có hiệu lực 24 giờ trước."""
    return await conn.fetch(
        """
        SELECT p.*, prev.price AS previous_price,
               ROUND((prev.price - p.current_price) * 100.0 / prev.price, 1) AS drop_percent
        FROM products p
        CROSS JOIN LATERAL (
            SELECT price FROM product_prices
            WHERE product_id = p.id AND recorded_at <= $1::timestamptz - INTERVAL '24 hours'
            ORDER BY recorded_at DESC LIMIT 1
        ) prev
        WHERE p.status = 'active' AND p.in_stock IS TRUE AND p.current_price IS NOT NULL
          AND prev.price > 0 AND p.current_price < prev.price
          AND (prev.price - p.current_price) * 100.0 / prev.price >= $2
        ORDER BY drop_percent DESC, p.id
        LIMIT $3
        """,
        now, min_percent, limit,
    )


async def product_history(conn: Executor, product_id: int, since: datetime | None) -> list[asyncpg.Record]:
    return await conn.fetch(
        """
        SELECT recorded_at AS t, price FROM product_prices
        WHERE product_id = $1 AND ($2::timestamptz IS NULL OR recorded_at >= $2)
        ORDER BY recorded_at
        """,
        product_id, since,
    )


async def record_success_locked(
    conn: asyncpg.Connection, product_id: int, snap: ProductSnapshot, now: datetime, next_check_at: datetime | None,
) -> bool:
    await conn.execute(
        """
        UPDATE products SET status = 'active', fail_count = 0, last_error = NULL,
            title = $2, image_url = $3, current_price = $4, list_price = $5, in_stock = $6,
            variant_label = COALESCE($7, variant_label), last_checked_at = $8, next_check_at = $9,
            pre_voucher_price = $10, voucher_info = $11::jsonb
        WHERE id = $1
        """,
        product_id, snap.title or None, snap.image_url, snap.price, snap.list_price, snap.in_stock,
        snap.variant_label, now, next_check_at, snap.pre_voucher_price,
        json.dumps(snap.voucher_info) if snap.voucher_info is not None else None,
    )
    # Chỉ ghi lịch sử khi giá/tồn kho đổi hoặc bản ghi trước đã quá 24h (idempotent khi xử lý lại)
    inserted = await conn.fetchval(
        """
        WITH last AS (
            SELECT price, in_stock, recorded_at FROM product_prices
            WHERE product_id = $1 ORDER BY recorded_at DESC LIMIT 1
        )
        INSERT INTO product_prices (product_id, price, list_price, in_stock, recorded_at, pre_voucher_price)
        SELECT $1, $2, $3, $4, $5, $7
        WHERE NOT EXISTS (SELECT 1 FROM last)
           OR EXISTS (SELECT 1 FROM last WHERE price <> $2 OR in_stock IS DISTINCT FROM $4 OR recorded_at <= $5::timestamptz - $6::interval)
        RETURNING id
        """,
        product_id, snap.price, snap.list_price, snap.in_stock, now, PRICE_REFRESH_AFTER, snap.pre_voucher_price,
    )
    return inserted is not None


async def record_failure(
    conn: Executor, product_id: int, result: str, now: datetime, has_active_watch: bool = False,
) -> str:
    row = await conn.fetchrow(
        "SELECT status, fail_count, last_error, last_viewed_at FROM products WHERE id = $1", product_id)
    if row is None:
        return "skipped"
    fail_count = row["fail_count"] + 1
    status = row["status"]
    if result == "not_found" and row["last_error"] == "not_found" and fail_count >= UNAVAILABLE_AFTER_NOT_FOUND:
        status = "unavailable"
    elif fail_count >= BROKEN_AFTER:
        status = "broken"
    await conn.execute(
        """
        UPDATE products SET fail_count = $2, last_error = $3, status = $4, last_checked_at = $5, next_check_at = $6
        WHERE id = $1
        """,
        product_id, fail_count, result, status, now,
        next_check_after_failure(now, fail_count, status, row["last_viewed_at"], has_active_watch),
    )
    return status


async def defer_product(conn: Executor, product_id: int, until: datetime) -> None:
    await conn.execute("UPDATE products SET next_check_at = $2 WHERE id = $1", product_id, until)


async def claim_due_products(
    conn: asyncpg.Connection, now: datetime, limit: int = 200, lease: timedelta = CLAIM_LEASE,
) -> list[int]:
    """Chọn sản phẩm đến hạn và dời next_check_at lên trước (lease) trong cùng transaction,
    nên scheduler chạy chồng/chạy lại không đẩy job trùng."""
    async with conn.transaction():
        ids = [r["id"] for r in await conn.fetch(
            """
            SELECT id FROM products WHERE next_check_at <= $1 AND shop <> ALL($3::text[])
            ORDER BY next_check_at LIMIT $2 FOR UPDATE SKIP LOCKED
            """,
            now, limit, sorted(AGENT_SHOPS),
        )]
        if ids:
            await conn.execute("UPDATE products SET next_check_at = $2 WHERE id = ANY($1)", ids, now + lease)
    return ids


async def reset_broken(conn: Executor, shop: str, now: datetime) -> int:
    result = await conn.execute(
        "UPDATE products SET fail_count = 0, next_check_at = $2 WHERE shop = $1 AND status = 'broken'", shop, now,
    )
    return int(result.split()[-1])


async def shop_health(conn: Executor, now: datetime, window: timedelta = SHOP_HEALTH_WINDOW) -> dict[str, tuple[int, int]]:
    """{sàn: (số sản phẩm cào trong window, số lần gần nhất lỗi parse/tạm thời)}.

    Lấy từ Postgres vì counter của pod worker (KEDA scale về 0) sống quá ngắn để Prometheus tính rate.
    not_found không tính là sàn hỏng (sản phẩm ngừng bán là bình thường).
    """
    rows = await conn.fetch(
        """
        SELECT shop, count(*) AS checked,
               count(*) FILTER (WHERE last_error IN ('parse_error', 'transient')) AS failed
        FROM products WHERE last_checked_at >= $1::timestamptz - $2::interval
        GROUP BY shop
        """,
        now, window,
    )
    return {r["shop"]: (r["checked"], r["failed"]) for r in rows}
