"""Giới hạn tốc độ theo IP cho API, bộ đếm trên redis-queue (có persistence, không bị LRU xóa)."""
import logging

import redis.asyncio as aioredis

from app.queue.ratelimit import allow_request

logger = logging.getLogger("pricebot.api.limits")


async def within_rate_limit(queue: aioredis.Redis, key: str, limit: int, window_seconds: int) -> bool:
    """redis-queue lỗi thì cho qua: không chặn người dùng vì hạ tầng phụ."""
    try:
        return await allow_request(queue, key, limit, window_seconds)
    except Exception as exc:
        logger.warning("Không kiểm tra được giới hạn tốc độ %s (redis-queue lỗi), cho qua: %s", key, exc)
        return True


def client_ip(request) -> str:
    return request.client.host if request.client else "unknown"
