"""Truy vấn Postgres cho watch. Các hàm nhận asyncpg Connection hoặc Pool."""
from datetime import datetime

import asyncpg

from app.products.schedule import WATCHED_INTERVAL

Executor = asyncpg.Connection | asyncpg.Pool
UPDATABLE = ("target_price", "notify_any_drop", "is_active")


async def has_active_watch(conn: Executor, product_id: int) -> bool:
    return await conn.fetchval(
        "SELECT EXISTS (SELECT 1 FROM watches WHERE product_id = $1 AND is_active)", product_id)


async def count_watched_products(conn: Executor, shop: str) -> int:
    """Số sản phẩm của sàn đang có ít nhất một watch bật."""
    return await conn.fetchval(
        "SELECT count(DISTINCT w.product_id) FROM watches w JOIN products p ON p.id = w.product_id "
        "WHERE w.is_active AND p.shop = $1",
        shop,
    )


async def count_active_on_shop(conn: Executor, chat_id: int, shop: str, exclude_product_id: int) -> int:
    return await conn.fetchval(
        "SELECT count(*) FROM watches w JOIN products p ON p.id = w.product_id "
        "WHERE w.chat_id = $1 AND w.is_active AND p.shop = $2 AND w.product_id <> $3",
        chat_id, shop, exclude_product_id,
    )


async def count_active(conn: Executor, chat_id: int, exclude_product_id: int | None = None) -> int:
    return await conn.fetchval(
        "SELECT count(*) FROM watches WHERE chat_id = $1 AND is_active "
        "AND ($2::bigint IS NULL OR product_id <> $2)",
        chat_id, exclude_product_id,
    )


async def upsert_watch(
    conn: Executor, chat_id: int, product_id: int, target_price: int | None, notify_any_drop: bool,
) -> tuple[asyncpg.Record, bool]:
    row = await conn.fetchrow(
        """
        INSERT INTO watches (chat_id, product_id, target_price, notify_any_drop)
        VALUES ($1, $2, $3, $4)
        ON CONFLICT (chat_id, product_id) DO UPDATE
            SET target_price = EXCLUDED.target_price, notify_any_drop = EXCLUDED.notify_any_drop,
                is_active = TRUE,
                -- Chỉ bật lại khi đổi ngưỡng hoặc bật lại watch đã tạm dừng: lưu lại cùng ngưỡng không báo trùng
                armed = CASE WHEN watches.target_price IS DISTINCT FROM EXCLUDED.target_price OR NOT watches.is_active
                             THEN TRUE ELSE watches.armed END
        RETURNING *, (xmax = 0) AS created
        """,
        chat_id, product_id, target_price, notify_any_drop,
    )
    return row, bool(row["created"])


async def start_watching(conn: Executor, product_id: int, now: datetime) -> None:
    """Có người theo dõi: cào lại trong vòng WATCHED_INTERVAL (kể cả khi đã dừng cào)."""
    await conn.execute(
        "UPDATE products SET next_check_at = LEAST(COALESCE(next_check_at, $2), $2::timestamptz + $3::interval) "
        "WHERE id = $1",
        product_id, now, WATCHED_INTERVAL,
    )


async def get_watch(conn: Executor, watch_id: int, chat_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow("SELECT * FROM watches WHERE id = $1 AND chat_id = $2", watch_id, chat_id)


async def list_watches(conn: Executor, chat_id: int) -> list[tuple[asyncpg.Record, asyncpg.Record]]:
    watches = await conn.fetch(
        "SELECT * FROM watches WHERE chat_id = $1 ORDER BY created_at DESC, id DESC", chat_id)
    if not watches:
        return []
    products = {r["id"]: r for r in await conn.fetch(
        "SELECT * FROM products WHERE id = ANY($1::bigint[])", [w["product_id"] for w in watches])}
    return [(w, products[w["product_id"]]) for w in watches]


async def update_watch(
    conn: Executor, watch_id: int, chat_id: int, changes: dict[str, object],
) -> asyncpg.Record | None:
    """Đổi ngưỡng hoặc bật lại → armed = TRUE (để lần chạm ngưỡng sau vẫn báo).
    Bỏ hết điều kiện → asyncpg.CheckViolationError (ck_watches_has_condition)."""
    fields = {k: v for k, v in changes.items() if k in UPDATABLE}
    if not fields:
        return await get_watch(conn, watch_id, chat_id)
    sets = [f"{k} = ${i}" for i, k in enumerate(fields, start=3)]
    rearm = "target_price" in fields or fields.get("is_active") is True
    if rearm:
        sets.append("armed = TRUE")
    return await conn.fetchrow(
        f"UPDATE watches SET {', '.join(sets)} WHERE id = $1 AND chat_id = $2 RETURNING *",
        watch_id, chat_id, *fields.values(),
    )


async def delete_watch(conn: Executor, watch_id: int, chat_id: int) -> bool:
    result = await conn.execute("DELETE FROM watches WHERE id = $1 AND chat_id = $2", watch_id, chat_id)
    return result.endswith(" 1")


async def active_watchers(conn: Executor, product_id: int) -> list[asyncpg.Record]:
    """Watch đang bật của sản phẩm mà người dùng còn nhận được tin.

    Khóa các dòng watch (FOR UPDATE OF w): gọi trong transaction của worker thì PATCH/xóa chen giữa phải chờ
    worker ghi xong armed, và worker luôn đọc bản mới nhất sau khi PATCH commit."""
    return await conn.fetch(
        """
        SELECT w.id, w.chat_id, w.target_price, w.notify_any_drop, w.armed
        FROM watches w JOIN users u ON u.chat_id = w.chat_id
        WHERE w.product_id = $1 AND w.is_active AND u.can_receive_messages
        ORDER BY w.id
        FOR UPDATE OF w
        """,
        product_id,
    )
