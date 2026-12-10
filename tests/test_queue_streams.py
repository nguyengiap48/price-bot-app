from app.queue.streams import (
    GROUP, STREAM_CRAWL, ack, claim_stale, enqueue_crawl, ensure_group, queue_lag, read_batch,
)


async def test_enqueue_read_ack(queue):
    await ensure_group(queue)
    await enqueue_crawl(queue, 42, "new")
    [(mid, fields)] = await read_batch(queue, "w1", block_ms=100)
    assert {k: fields[k] for k in ("product_id", "reason")} == {"product_id": "42", "reason": "new"}
    assert float(fields["enqueued_at"]) > 0
    await ack(queue, mid)
    assert (await queue.xpending(STREAM_CRAWL, GROUP))["pending"] == 0


async def test_read_batch_empty_returns_list(queue):
    await ensure_group(queue)
    assert await read_batch(queue, "w1", block_ms=50) == []


async def test_claim_stale_takes_message_from_dead_consumer(queue):
    await ensure_group(queue)
    await enqueue_crawl(queue, 7, "scheduled")
    await read_batch(queue, "dead", block_ms=100)  # nhận nhưng không ack
    claimed = await claim_stale(queue, "alive", min_idle_ms=0)
    assert [f["product_id"] for _, f in claimed] == ["7"]


async def test_queue_lag_counts_undelivered(queue):
    assert await queue_lag(queue) is None
    await ensure_group(queue)
    for i in range(3):
        await enqueue_crawl(queue, i, "scheduled")
    assert await queue_lag(queue) == 3
    await read_batch(queue, "w", count=1, block_ms=100)
    assert await queue_lag(queue) == 2


async def test_ensure_group_is_idempotent(queue):
    await ensure_group(queue)
    await ensure_group(queue)
