"""Nghiệp vụ API sản phẩm: chuyển dòng DB sang schema, khoảng thời gian biểu đồ, thao tác hàng đợi an toàn."""
from datetime import datetime, timedelta

import asyncpg
import redis.asyncio as aioredis

from app.api.schemas import ProductOut
from app.api.limits import within_rate_limit
from app.products.repo import decode_voucher_info
from app.queue.streams import enqueue_new_product  # noqa: F401  (re-export cho code cũ)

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
        pre_voucher_price=row.get("pre_voucher_price"), voucher_info=decode_voucher_info(row.get("voucher_info")),
    ).model_dump()


def since_for(range_key: str, now: datetime) -> datetime | None:
    lookback = RANGE_LOOKBACK[range_key]
    return now - lookback if lookback else None


async def within_add_limit(queue: aioredis.Redis, ip: str, limit: int, window_seconds: int) -> bool:
    """Giới hạn thêm sản phẩm theo IP; redis-queue lỗi thì cho qua."""
    return await within_rate_limit(queue, f"ratelimit:add:{ip}", limit, window_seconds)
