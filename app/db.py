import asyncio
import json
import logging
import asyncpg
import redis.asyncio as aioredis
from app.config import settings

logger = logging.getLogger("pricebot.db")

async def create_db_pool(dsn: str | None = None, retries: int = 15, delay: float = 3.0) -> asyncpg.Pool:
    """Kết nối PostgreSQL có cơ chế retry chờ Pod Database khởi tạo xong.

    Schema do Alembic quản lý (Job migrate trên K8s), không tạo ở đây.
    """
    for attempt in range(1, retries + 1):
        try:
            pool = await asyncpg.create_pool(dsn=dsn or settings.DATABASE_URL, min_size=1, max_size=5)
            async with pool.acquire() as conn:
                await conn.execute("SELECT 1")
            logger.info("Đã kết nối PostgreSQL thành công.")
            return pool
        except Exception as exc:
            logger.warning(
                "Chờ PostgreSQL sẵn sàng (lần %d/%d): %s", attempt, retries, exc
            )
            if attempt == retries:
                raise
            await asyncio.sleep(delay)
    raise RuntimeError("Không thể kết nối PostgreSQL")


async def create_redis_client(url: str | None = None, retries: int = 15, delay: float = 2.0) -> aioredis.Redis:
    """Kết nối Redis có cơ chế retry chờ Pod Redis sẵn sàng."""
    client = aioredis.from_url(url or settings.REDIS_URL, decode_responses=True)
    for attempt in range(1, retries + 1):
        try:
            await client.ping()
            logger.info("Đã kết nối Redis thành công.")
            return client
        except Exception as exc:
            logger.warning("Chờ Redis sẵn sàng (lần %d/%d): %s", attempt, retries, exc)
            if attempt == retries:
                raise
            await asyncio.sleep(delay)
    return client


async def cache_latest_prices(redis_client: aioredis.Redis, records: list[dict]) -> None:
    """Lưu bảng giá mới nhất vào Redis để lệnh /now phản hồi tức thì."""
    if not records:
        return
    await redis_client.set("prices:latest_all", json.dumps(records), ex=1800)


async def get_cached_prices(redis_client: aioredis.Redis) -> list[dict] | None:
    raw = await redis_client.get("prices:latest_all")
    if not raw:
        return None
    return json.loads(raw)
