"""Tạo/bật lại watch dùng chung cho API và bot.

Giới hạn số watch được giữ nguyên tử bằng cách khóa dòng users của người dùng trong transaction:
hai yêu cầu song song của cùng người dùng chạy lần lượt, không vượt quá giới hạn.
"""
from datetime import datetime

import asyncpg

from app.watches import repo


class WatchLimitReached(Exception):
    pass


class ProductNotFound(Exception):
    pass


async def _lock_user(conn: asyncpg.Connection, chat_id: int) -> None:
    await conn.execute("SELECT 1 FROM users WHERE chat_id = $1 FOR UPDATE", chat_id)


async def reactivate_allowed(conn: asyncpg.Connection, chat_id: int, product_id: int, limit: int) -> bool:
    """Gọi trong transaction trước khi bật lại một watch đã tạm dừng."""
    await _lock_user(conn, chat_id)
    return await repo.count_active(conn, chat_id, exclude_product_id=product_id) < limit


async def create_watch(
    pool: asyncpg.Pool, chat_id: int, product_id: int, target_price: int | None, notify_any_drop: bool,
    now: datetime, limit: int,
) -> tuple[asyncpg.Record, asyncpg.Record, bool]:
    """Tạo hoặc cập nhật watch (upsert) → (watch, product, created)."""
    async with pool.acquire() as conn, conn.transaction():
        await _lock_user(conn, chat_id)
        # Khóa product trước watch, cùng thứ tự với worker (product → watch): tránh deadlock khi lưu lại
        # theo dõi đúng lúc worker đang ghi giá sản phẩm đó
        product = await conn.fetchrow("SELECT * FROM products WHERE id = $1 FOR UPDATE", product_id)
        if product is None:
            raise ProductNotFound(product_id)
        if await repo.count_active(conn, chat_id, exclude_product_id=product_id) >= limit:
            raise WatchLimitReached(limit)
        watch, created = await repo.upsert_watch(conn, chat_id, product_id, target_price, notify_any_drop)
        await repo.start_watching(conn, product_id, now)
    return watch, product, created
