"""Worker cào giá sản phẩm: đọc stream crawl:products theo consumer group, ghi giá vào Postgres.

Chạy: python -m app.product_worker  (Deployment, KEDA scale theo lag của hàng đợi)
"""
import asyncio
import logging
import os
import signal
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import asyncpg
import httpx
import redis.asyncio as aioredis

from app.config import settings
from app.db import create_db_pool
from app.alerts.service import record_crawl_failure, record_crawl_success
from app.metrics import PRODUCT_CRAWL_DURATION, PRODUCT_CRAWL_TOTAL, start_metrics_server
from app.products import repo
from app.queue import create_queue_client
from app.queue.ratelimit import DomainRateLimiter
from app.queue.streams import ack, claim_stale, ensure_group, read_batch
from app.shops import get_adapter
from app.shops.base import Blocked, ParsedUrl, ShopError
from app.shops.http import create_shop_client

logger = logging.getLogger("pricebot.product_worker")

MAX_RATE_WAIT_SECONDS = 30.0      # chờ lâu hơn thì dời sản phẩm thay vì giữ worker
STALE_MESSAGE_MS = 600_000        # message chưa ack quá 10 phút: coi như worker cũ đã chết


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class WorkerContext:
    pool: asyncpg.Pool
    queue: aioredis.Redis
    client: httpx.AsyncClient
    limiter: DomainRateLimiter
    now: Callable[[], datetime] = _utcnow
    sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep)


async def process_product(ctx: WorkerContext, product_id: int, enqueued_at: float | None = None) -> str:
    product = await repo.get_product(ctx.pool, product_id)
    if product is None:
        return "skipped"
    last = product["last_checked_at"]
    if enqueued_at is not None and last is not None and last.timestamp() >= enqueued_at:
        return "skipped"  # đã cào sau khi job này được đẩy (job trùng/cũ): không gọi sàn lần nữa
    shop = product["shop"]
    try:
        adapter = get_adapter(shop)
    except KeyError:
        logger.error("Sản phẩm %d thuộc sàn không còn hỗ trợ: %s", product_id, shop)
        return "skipped"
    if adapter.agent_only:
        return "skipped"  # do máy đọc gửi giá về; job lạc vào hàng đợi thì bỏ qua

    wait = await ctx.limiter.reserve(shop)
    if wait > MAX_RATE_WAIT_SECONDS:
        await repo.defer_product(ctx.pool, product_id, ctx.now() + timedelta(seconds=wait))
        return "deferred"
    if wait > 0:
        await ctx.sleep(wait)

    parsed = ParsedUrl(shop, product["external_id"], product["variant_id"], product["canonical_url"])
    started = time.perf_counter()
    try:
        snap = await adapter.fetch(ctx.client, parsed)
    except Blocked as exc:
        seconds = await ctx.limiter.penalize(shop)
        logger.warning("Sàn %s chặn bot (%s): tạm dừng %ds", shop, exc, seconds)
        await repo.defer_product(ctx.pool, product_id, ctx.now() + timedelta(seconds=seconds))
        result = "blocked"
    except ShopError as exc:
        logger.info("Cào sản phẩm %d lỗi %s: %s", product_id, exc.result, exc)
        await record_crawl_failure(ctx.pool, ctx.queue, product_id, exc.result, ctx.now())
        result = exc.result
    except Exception:
        # Lỗi lập trình trong adapter: không để worker chết, tính là lỗi parse để cảnh báo bắt được
        logger.exception("Adapter %s ném lỗi bất ngờ với sản phẩm %d", shop, product_id)
        await record_crawl_failure(ctx.pool, ctx.queue, product_id, "parse_error", ctx.now())
        result = "parse_error"
    else:
        # Ghi giá + xét watch + đẩy tin trong một transaction (redis lỗi → rollback, message không ack)
        await record_crawl_success(ctx.pool, ctx.queue, product_id, snap, ctx.now())
        result = "ok"
    finally:
        PRODUCT_CRAWL_DURATION.labels(shop=shop).observe(time.perf_counter() - started)
    PRODUCT_CRAWL_TOTAL.labels(shop=shop, result=result).inc()
    return result


# Lỗi kết nối: để nổi lên, không ack — message được nhận lại khi hạ tầng hồi phục
TRANSIENT_ERRORS = (
    aioredis.ConnectionError, aioredis.TimeoutError, OSError,
    asyncpg.PostgresConnectionError, asyncpg.ConnectionDoesNotExistError, asyncpg.CannotConnectNowError,
)


def _enqueued_at(fields: dict[str, str]) -> float | None:
    try:
        return float(fields["enqueued_at"])
    except (KeyError, TypeError, ValueError):
        return None


async def handle_message(ctx: WorkerContext, message_id: str, fields: dict[str, str]) -> None:
    raw = (fields or {}).get("product_id", "")
    if not raw.isdigit():
        logger.error("Bỏ message %s không hợp lệ: %r", message_id, fields)
        await ack(ctx.queue, message_id)
        return
    product_id = int(raw)
    try:
        await process_product(ctx, product_id, _enqueued_at(fields))
    except TRANSIENT_ERRORS:
        raise
    except Exception:
        # Lỗi bất ngờ (vd dữ liệu không ghi được): ack để không lặp vô hạn, ghi lỗi để sản phẩm giãn lịch rồi broken.
        # Postgres vẫn là nguồn sự thật: scheduler nhặt lại theo next_check_at.
        logger.exception("Lỗi bất ngờ khi xử lý sản phẩm %d (message %s)", product_id, message_id)
        try:
            await record_crawl_failure(ctx.pool, ctx.queue, product_id, "parse_error", ctx.now())
        except Exception:
            logger.exception("Không ghi được lỗi cho sản phẩm %d", product_id)
    await ack(ctx.queue, message_id)


async def run_loop(ctx: WorkerContext, consumer: str, stop: asyncio.Event) -> None:
    await ensure_group(ctx.queue)
    while not stop.is_set():
        try:
            messages = await claim_stale(ctx.queue, consumer, STALE_MESSAGE_MS)
            if not messages:
                messages = await read_batch(ctx.queue, consumer, count=1, block_ms=5000)
            for message_id, fields in messages:
                await handle_message(ctx, message_id, fields)
        except (*TRANSIENT_ERRORS, asyncpg.PostgresError) as exc:
            logger.warning("Lỗi kết nối hàng đợi/DB, thử lại sau 5s: %s", exc)
            await asyncio.sleep(5)


async def main() -> None:
    start_metrics_server(8000)
    pool = await create_db_pool()
    queue = create_queue_client(socket_timeout=10)
    client = create_shop_client()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows khi chạy thử cục bộ
            pass
    ctx = WorkerContext(pool=pool, queue=queue, client=client,
                        limiter=DomainRateLimiter(queue, settings.SHOP_MIN_INTERVAL_SECONDS))
    consumer = os.getenv("HOSTNAME", "product-worker")
    logger.info("Product worker %s bắt đầu đọc hàng đợi.", consumer)
    try:
        await run_loop(ctx, consumer, stop)
    finally:
        await client.aclose()
        await queue.aclose()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
