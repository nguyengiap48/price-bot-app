"""Client cho redis-queue (Redis riêng có AOF, noeviction): hàng đợi và bộ đếm giới hạn tốc độ."""
import redis.asyncio as aioredis

from app.config import settings


def create_queue_client(url: str | None = None, socket_timeout: float | None = 2.0) -> aioredis.Redis:
    """Không ping lúc tạo; worker dùng XREADGROUP BLOCK nên cần socket_timeout dài hơn thời gian block."""
    return aioredis.from_url(
        url or settings.REDIS_QUEUE_URL,
        decode_responses=True,
        socket_timeout=socket_timeout,
        socket_connect_timeout=2.0,
    )
