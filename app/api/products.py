"""Nghiệp vụ API sản phẩm: chuyển dòng DB sang schema, khoảng thời gian biểu đồ, thao tác hàng đợi an toàn."""
import logging
from datetime import datetime, timedelta

import asyncpg
import redis.asyncio as aioredis

from app.api.schemas import ProductOut
from app.queue.ratelimit import allow_request
from app.queue.streams import enqueue_crawl, ensure_group

logger = logging.getLogger("pricebot.api.products")

RANGE_LOOKBACK: dict[str, timedelta | None] = {
    "7d": timedelta(days=7),
    "30d": timedelta(days=30),
    "90d": timedelta(days=90),
    "all": None,
}


def to_product_out(row: asyncpg.Record) -> dict:
    return ProductOut(
        id=row["id"], shop=row["shop"], url=row["canonical_url"], title=row["title"], image_url=row["image_url"],
        current_price=row["current_price"], list_price=row["list_price"], in_stock=row["in_stock"],
        status=row["status"], variant_label=row["variant_label"], last_checked_at=row["last_checked_at"],
    ).model_dump()


def since_for(range_key: str, now: datetime) -> datetime | None:
    lookback = RANGE_LOOKBACK[range_key]
    return now - lookback if lookback else None


async def within_add_limit(queue: aioredis.Redis, ip: str, limit: int, window_seconds: int) -> bool:
    """Giới hạn theo IP; redis-queue lỗi thì cho qua (không chặn người dùng vì hạ tầng phụ)."""
    try:
        return await allow_request(queue, f"ratelimit:add:{ip}", limit, window_seconds)
    except Exception as exc:
        logger.warning("Không kiểm tra được giới hạn tốc độ (redis-queue lỗi), cho qua: %s", exc)
        return True


async def enqueue_new_product(queue: aioredis.Redis, product_id: int) -> bool:
    """Đẩy job cào ngay; lỗi thì trả False và scheduler vẫn nhặt vì next_check_at = now."""
    try:
        await ensure_group(queue)
        await enqueue_crawl(queue, product_id, "new")
        return True
    except Exception as exc:
        logger.warning("Không đẩy được job cào sản phẩm %d (scheduler sẽ nhặt sau): %s", product_id, exc)
        return False
