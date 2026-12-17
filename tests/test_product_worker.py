from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from prometheus_client import REGISTRY

from app import product_worker
from app.product_worker import WorkerContext, handle_message, process_product
from app.products import repo
from app.queue.ratelimit import DomainRateLimiter
from app.queue.streams import GROUP, STREAM_CRAWL, ensure_group, read_batch
from app.shops import parse_product_url
from app.shops.http import create_shop_client

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
TIKI_JSON = (Path(__file__).parent / "fixtures" / "shops" / "tiki_278628812.json").read_bytes()


async def _no_sleep(_seconds: float) -> None:
    return None


def _ctx(db_pool, queue, respond, calls):
    def handler(request):
        calls.append(str(request.url))
        return respond(request)

    return WorkerContext(
        pool=db_pool,
        queue=queue,
        client=create_shop_client(transport=httpx.MockTransport(handler)),
        limiter=DomainRateLimiter(queue, 0.001),
        now=lambda: NOW,
        sleep=_no_sleep,
    )


@pytest.fixture
def calls():
    return []


@pytest.fixture
def tiki_ctx(db_pool, queue, calls):
    return _ctx(db_pool, queue, lambda r: httpx.Response(200, content=TIKI_JSON), calls)


@pytest.fixture
def blocked_ctx(db_pool, queue, calls):
    return _ctx(db_pool, queue, lambda r: httpx.Response(429), calls)


@pytest.fixture
def broken_ctx(db_pool, queue, calls):
    return _ctx(db_pool, queue, lambda r: httpx.Response(200, json=["not", "a", "product"]), calls)


@pytest.fixture
async def tiki_product_id(db_pool):
    row, _ = await repo.upsert_product(
        db_pool, parse_product_url("https://tiki.vn/apple-iphone-17-pro-p278628812.html?spid=278630772"), NOW)
    return row["id"]


async def test_process_success_records_price(db_pool, tiki_ctx, tiki_product_id):
    assert await process_product(tiki_ctx, tiki_product_id) == "ok"
    row = await repo.get_product(db_pool, tiki_product_id)
    assert (row["status"], row["current_price"], row["title"]) == ("active", 30350000, "Apple iPhone 17 Pro")
    assert NOW + timedelta(hours=21) <= row["next_check_at"] <= NOW + timedelta(hours=27)


async def test_reprocessing_same_snapshot_does_not_duplicate_price(db_pool, tiki_ctx, tiki_product_id):
    await process_product(tiki_ctx, tiki_product_id)
    await process_product(tiki_ctx, tiki_product_id)
    assert await db_pool.fetchval("SELECT count(*) FROM product_prices") == 1


async def test_blocked_penalizes_shop_and_defers(db_pool, blocked_ctx, tiki_product_id):
    assert await process_product(blocked_ctx, tiki_product_id) == "blocked"
    row = await repo.get_product(db_pool, tiki_product_id)
    assert row["fail_count"] == 0 and row["next_check_at"] == NOW + timedelta(seconds=60)


async def test_long_rate_wait_defers_without_fetching(db_pool, queue, tiki_ctx, tiki_product_id, calls):
    await DomainRateLimiter(queue, 2.0).penalize("tiki")  # chặn sàn 60s
    assert await process_product(tiki_ctx, tiki_product_id) == "deferred"
    assert calls == []
    assert (await repo.get_product(db_pool, tiki_product_id))["next_check_at"] > NOW + timedelta(seconds=30)


async def test_unexpected_adapter_error_counts_as_parse_error(db_pool, broken_ctx, tiki_product_id):
    assert await process_product(broken_ctx, tiki_product_id) == "parse_error"
    assert (await repo.get_product(db_pool, tiki_product_id))["fail_count"] == 1


async def test_missing_product_is_skipped(tiki_ctx):
    assert await process_product(tiki_ctx, 999999) == "skipped"


async def test_handle_message_acks_bad_payload(queue, tiki_ctx):
    await ensure_group(queue)
    await queue.xadd(STREAM_CRAWL, {"product_id": "abc"})
    [(mid, fields)] = await read_batch(queue, "w", block_ms=100)
    await handle_message(tiki_ctx, mid, fields)
    assert (await queue.xpending(STREAM_CRAWL, GROUP))["pending"] == 0


async def test_handle_message_processes_and_acks(db_pool, queue, tiki_ctx, tiki_product_id):
    await ensure_group(queue)
    await queue.xadd(STREAM_CRAWL, {"product_id": str(tiki_product_id), "reason": "new"})
    [(mid, fields)] = await read_batch(queue, "w", block_ms=100)
    await handle_message(tiki_ctx, mid, fields)
    assert (await queue.xpending(STREAM_CRAWL, GROUP))["pending"] == 0
    assert (await repo.get_product(db_pool, tiki_product_id))["status"] == "active"


async def test_crawl_metric_incremented(tiki_ctx, tiki_product_id):
    labels = {"shop": "tiki", "result": "ok"}
    before = REGISTRY.get_sample_value("product_crawl_total", labels) or 0
    await process_product(tiki_ctx, tiki_product_id)
    assert REGISTRY.get_sample_value("product_crawl_total", labels) == before + 1


async def test_adapter_bug_counts_as_parse_error_and_worker_survives(db_pool, tiki_ctx, tiki_product_id, monkeypatch):
    from app.shops import get_adapter

    async def boom(client, product):
        raise RuntimeError("bug trong adapter")

    monkeypatch.setattr(get_adapter("tiki"), "fetch", boom)
    assert await process_product(tiki_ctx, tiki_product_id) == "parse_error"
    assert (await repo.get_product(db_pool, tiki_product_id))["last_error"] == "parse_error"


async def test_message_enqueued_before_last_crawl_is_skipped(tiki_ctx, tiki_product_id, calls):
    # Final review #3b: job cũ (đẩy trước lần cào gần nhất) không cào lại
    assert await process_product(tiki_ctx, tiki_product_id) == "ok"
    stale = (NOW - timedelta(minutes=1)).timestamp()
    assert await process_product(tiki_ctx, tiki_product_id, enqueued_at=stale) == "skipped"
    assert len(calls) == 1
    fresh = (NOW + timedelta(minutes=1)).timestamp()
    assert await process_product(tiki_ctx, tiki_product_id, enqueued_at=fresh) == "ok"


async def test_unexpected_error_acks_and_counts_failure(db_pool, queue, tiki_ctx, tiki_product_id, monkeypatch):
    # Final review #5: lỗi bất ngờ (vd DataError khi ghi DB) không làm worker thoát và không lặp vô hạn
    async def boom(*args, **kwargs):
        raise ValueError("value out of int64 range")

    monkeypatch.setattr(product_worker, "record_crawl_success", boom)
    await ensure_group(queue)
    await queue.xadd(STREAM_CRAWL, {"product_id": str(tiki_product_id), "reason": "scheduled"})
    [(mid, fields)] = await read_batch(queue, "w", block_ms=100)
    await handle_message(tiki_ctx, mid, fields)
    assert (await queue.xpending(STREAM_CRAWL, GROUP))["pending"] == 0
    assert (await repo.get_product(db_pool, tiki_product_id))["last_error"] == "parse_error"


async def test_redis_down_during_alert_leaves_crawl_message_pending(db_pool, queue, tiki_ctx, tiki_product_id,
                                                                    monkeypatch):
    # Review Focus GĐ3 #2 ở mức worker: redis-queue lỗi lúc đẩy tin → rollback, message crawl không bị ack
    import redis.asyncio as aioredis

    from app.alerts import service

    async def down(*_a, **_k):
        raise aioredis.ConnectionError("queue down")

    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1)")
    await db_pool.execute("INSERT INTO watches (chat_id, product_id, target_price) VALUES (1, $1, 999999999999)",
                          tiki_product_id)
    monkeypatch.setattr(service, "enqueue_notification", down)
    await ensure_group(queue)
    await queue.xadd(STREAM_CRAWL, {"product_id": str(tiki_product_id), "reason": "new"})
    [(mid, fields)] = await read_batch(queue, "w", block_ms=100)
    with pytest.raises(aioredis.ConnectionError):
        await handle_message(tiki_ctx, mid, fields)
    assert (await queue.xpending(STREAM_CRAWL, GROUP))["pending"] == 1
    assert (await repo.get_product(db_pool, tiki_product_id))["current_price"] is None


async def test_worker_skips_agent_shop(db_pool, tiki_ctx, calls):
    from app.products import repo as products_repo
    from app.shops import parse_product_url as parse
    row, _ = await products_repo.upsert_product(db_pool, parse("https://shopee.vn/product/1/2"), NOW)
    assert await process_product(tiki_ctx, row["id"]) == "skipped"
    assert calls == []
    assert (await products_repo.get_product(db_pool, row["id"]))["fail_count"] == 0
