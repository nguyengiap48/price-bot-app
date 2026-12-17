"""CronJob: chọn sản phẩm đến hạn cào và đẩy vào hàng đợi crawl:products.

Chạy: python -m app.scheduler
"""
import asyncio
import logging
from datetime import datetime, timezone

import asyncpg
import redis.asyncio as aioredis

from app.auth.repo import purge_expired_sessions
from app.db import create_db_pool
from app.metrics import push_scheduler_metrics
from app.products.repo import claim_due_products, shop_health
from app.queue import create_queue_client
from app.queue.streams import enqueue_crawl, ensure_group, queue_lag
from app.shopee.agent import agent_snapshot

logger = logging.getLogger("pricebot.scheduler")


async def run_scheduler(pool: asyncpg.Pool, queue: aioredis.Redis, now: datetime, limit: int = 200) -> int:
    # Dời next_check_at trước (commit) rồi mới XADD: chạy chồng/chạy lại không tạo job trùng.
    # Nếu XADD lỗi sau khi commit, sản phẩm được chọn lại khi hết lease (1 giờ).
    async with pool.acquire() as conn:
        ids = await claim_due_products(conn, now, limit=limit)
    if not ids:
        return 0
    await ensure_group(queue)
    for product_id in ids:
        await enqueue_crawl(queue, product_id, "scheduled")
    return len(ids)


async def main() -> None:
    pool = await create_db_pool()
    queue = create_queue_client()
    try:
        now = datetime.now(timezone.utc)
        enqueued = await run_scheduler(pool, queue, now)
        lag = await queue_lag(queue)
        health = await shop_health(pool, now)
        logger.info("Đã đẩy %d sản phẩm vào hàng đợi (lag hiện tại: %s).", enqueued, lag)
        agent = None
        try:
            async with pool.acquire() as conn:
                agent = await agent_snapshot(conn, now)
        except Exception as exc:  # số liệu phụ: không làm hỏng lần chạy scheduler
            logger.warning("Không đọc được trạng thái máy đọc Shopee: %s", exc)
        await push_scheduler_metrics(enqueued, lag, health, agent)
        try:
            purged = await purge_expired_sessions(pool, now)
            if purged:
                logger.info("Đã xóa %d session hết hạn.", purged)
        except Exception as exc:  # dọn dẹp phụ: không làm hỏng lần chạy scheduler
            logger.warning("Không dọn được session hết hạn: %s", exc)
    finally:
        await queue.aclose()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
