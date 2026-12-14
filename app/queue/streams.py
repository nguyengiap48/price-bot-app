"""Redis Streams với consumer group: hàng đợi cào sản phẩm (mặc định) và các stream khác (tham số stream/group)."""
import logging
import time
from typing import Literal

import redis.asyncio as aioredis
from redis.exceptions import ResponseError

STREAM_CRAWL = "crawl:products"
GROUP = "product-workers"
STREAM_MAXLEN = 10000

Message = tuple[str, dict[str, str]]


async def ensure_group(
    r: aioredis.Redis, stream: str = STREAM_CRAWL, group: str = GROUP, start_id: str = "$",
) -> None:
    try:
        await r.xgroup_create(stream, group, id=start_id, mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def enqueue_crawl(r: aioredis.Redis, product_id: int, reason: Literal["scheduled", "new", "manual"]) -> str:
    return await r.xadd(
        STREAM_CRAWL,
        # enqueued_at (giây Unix): worker bỏ job đã cũ hơn lần cào gần nhất của sản phẩm
        {"product_id": str(product_id), "reason": reason, "enqueued_at": f"{time.time():.3f}"},
        maxlen=STREAM_MAXLEN, approximate=True,
    )


async def read_batch(
    r: aioredis.Redis, consumer: str, count: int = 1, block_ms: int = 5000,
    stream: str = STREAM_CRAWL, group: str = GROUP,
) -> list[Message]:
    result = await r.xreadgroup(group, consumer, {stream: ">"}, count=count, block=block_ms)
    messages: list[Message] = []
    for _stream, entries in result or []:
        messages.extend((mid, fields) for mid, fields in entries)
    return messages


async def claim_stale(
    r: aioredis.Redis, consumer: str, min_idle_ms: int, count: int = 10,
    stream: str = STREAM_CRAWL, group: str = GROUP,
) -> list[Message]:
    """Nhận lại message đã giao cho worker khác nhưng chưa ack quá min_idle_ms (worker đã chết)."""
    result = await r.xautoclaim(stream, group, consumer, min_idle_time=min_idle_ms, start_id="0-0", count=count)
    entries = result[1] if result else []
    # Entry đã bị cắt khỏi stream (MAXLEN) trả về fields rỗng/None: bỏ qua
    return [(mid, fields) for mid, fields in entries if fields]


async def ack(r: aioredis.Redis, message_id: str, stream: str = STREAM_CRAWL, group: str = GROUP) -> None:
    await r.xack(stream, group, message_id)


async def queue_lag(r: aioredis.Redis) -> int | None:
    """Số message chưa giao cho worker nào (KEDA cũng scale theo chỉ số này)."""
    try:
        groups = await r.xinfo_groups(STREAM_CRAWL)
    except ResponseError:
        return None
    for g in groups:
        if g.get("name") == GROUP:
            lag = g.get("lag")
            return int(lag) if lag is not None else None
    return None


logger = logging.getLogger("pricebot.queue")


async def enqueue_new_product(queue: aioredis.Redis, product_id: int) -> bool:
    """Đẩy job cào ngay; lỗi thì trả False và scheduler vẫn nhặt vì next_check_at = now."""
    try:
        await ensure_group(queue)
        await enqueue_crawl(queue, product_id, "new")
        return True
    except Exception as exc:
        logger.warning("Không đẩy được job cào sản phẩm %d (scheduler sẽ nhặt sau): %s", product_id, exc)
        return False
