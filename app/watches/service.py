"""Tạo/bật lại watch dùng chung cho API và bot.

Giới hạn số watch được giữ nguyên tử bằng cách khóa dòng users của người dùng trong transaction:
hai yêu cầu song song của cùng người dùng chạy lần lượt, không vượt quá giới hạn.
"""
from datetime import datetime, timedelta

import asyncpg

from app.config import settings
from app.shopee.budget import is_overloaded, shopee_watch_interval
from app.shops import is_agent_shop
from app.watches import repo


class WatchLimitReached(Exception):
    pass


class ShopeeWatchLimitReached(WatchLimitReached):
    """Quá số watch đang bật cho sàn đọc bằng máy đọc (SHOPEE_WATCH_LIMIT)."""


class ShopeeOverloaded(WatchLimitReached):
    """Ngân sách trang của máy đọc đã kín: interval theo dõi giãn tới ngưỡng quá tải."""


class ProductNotFound(Exception):
    pass


async def _lock_user(conn: asyncpg.Connection, chat_id: int) -> None:
    await conn.execute("SELECT 1 FROM users WHERE chat_id = $1 FOR UPDATE", chat_id)


async def _check_agent_shop(conn: asyncpg.Connection, chat_id: int, product: asyncpg.Record) -> None:
    """Bật thêm một watch trên sản phẩm của máy đọc: kiểm giới hạn riêng và tải của máy đọc."""
    if not is_agent_shop(product["shop"]):
        return
    if await repo.count_active_on_shop(conn, chat_id, product["shop"], product["id"]) >= settings.SHOPEE_WATCH_LIMIT:
        raise ShopeeWatchLimitReached(settings.SHOPEE_WATCH_LIMIT)
    if await repo.has_active_watch(conn, product["id"]):
        return  # sản phẩm đã được đọc theo lịch theo dõi: không làm tăng tải
    watched = await repo.count_watched_products(conn, product["shop"]) + 1
    interval = shopee_watch_interval(
        watched, settings.SHOPEE_DAILY_PAGE_BUDGET, timedelta(seconds=settings.SHOPEE_WATCH_INTERVAL_SECONDS))
    if is_overloaded(interval):
        raise ShopeeOverloaded()


async def reactivate_allowed(conn: asyncpg.Connection, chat_id: int, product_id: int, limit: int) -> bool:
    """Gọi trong transaction trước khi bật lại một watch đã tạm dừng.
    Sản phẩm Shopee: ném ShopeeWatchLimitReached/ShopeeOverloaded khi vượt giới hạn riêng."""
    await _lock_user(conn, chat_id)
    if await repo.count_active(conn, chat_id, exclude_product_id=product_id) >= limit:
        return False
    product = await conn.fetchrow("SELECT * FROM products WHERE id = $1 FOR UPDATE", product_id)
    if product is not None:
        await _check_agent_shop(conn, chat_id, product)
    return True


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
        existing = await conn.fetchval(
            "SELECT is_active FROM watches WHERE chat_id = $1 AND product_id = $2", chat_id, product_id)
        if not existing:
            await _check_agent_shop(conn, chat_id, product)
        watch, created = await repo.upsert_watch(conn, chat_id, product_id, target_price, notify_any_drop)
        await repo.start_watching(conn, product_id, now)
    return watch, product, created
