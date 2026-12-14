import json

import httpx
import pytest

from app.notifier import (
    NotifierContext, NotifierTransientError, SendThrottle, TelegramSender, handle_notification,
)
from app.queue.notify import NOTIFY_GROUP, STREAM_NOTIFY, Notification, enqueue_notification, ensure_notify_group
from app.queue.streams import read_batch


def test_throttle_per_chat_and_global():
    t = [0.0]
    th = SendThrottle(global_per_second=25, per_chat_seconds=1.0, clock=lambda: t[0])
    assert th.delay_for(1) == 0
    th.mark_sent(1)
    assert th.delay_for(1) == pytest.approx(1.0)
    assert th.delay_for(2) == pytest.approx(0.04)
    t[0] = 1.0
    assert th.delay_for(1) == 0 and th.delay_for(2) == 0


def make_ctx(db_pool, queue, responses):
    """responses: list[(status, json)] trả lần lượt; lần cuối lặp lại nếu hết."""
    sent: list[dict] = []
    slept: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/botTOKEN/sendMessage"
        sent.append(json.loads(request.content))
        status, body = responses[min(len(sent), len(responses)) - 1]
        return httpx.Response(status, json=body)

    async def fake_sleep(seconds: float) -> None:
        slept.append(seconds)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    ctx = NotifierContext(pool=db_pool, queue=queue, sender=TelegramSender(client, "TOKEN"),
                          throttle=SendThrottle(1e9, 0.0), sleep=fake_sleep)
    ctx.sent, ctx.slept = sent, slept  # type: ignore[attr-defined]
    return ctx


async def push(queue, n: Notification) -> tuple[str, dict]:
    await enqueue_notification(queue, n)
    await ensure_notify_group(queue)
    [(mid, fields)] = await read_batch(queue, "n1", stream=STREAM_NOTIFY, group=NOTIFY_GROUP, block_ms=100)
    return mid, fields


async def pending_count(queue) -> int:
    return (await queue.xpending(STREAM_NOTIFY, NOTIFY_GROUP))["pending"]


async def test_ok_acks(db_pool, queue):
    ctx = make_ctx(db_pool, queue, [(200, {"ok": True})])
    mid, fields = await push(queue, Notification(1, "hi", "target", 3))
    assert await handle_notification(ctx, mid, fields) == "ok"
    assert ctx.sent[0] == {"chat_id": 1, "text": "hi", "parse_mode": "HTML", "disable_web_page_preview": True}
    assert await pending_count(queue) == 0


async def test_429_waits_and_resends(db_pool, queue):
    ctx = make_ctx(db_pool, queue, [(429, {"ok": False, "parameters": {"retry_after": 7}}), (200, {"ok": True})])
    mid, fields = await push(queue, Notification(1, "hi", "target", 3))
    assert await handle_notification(ctx, mid, fields) == "ok"
    assert 7 in ctx.slept and len(ctx.sent) == 2 and ctx.sent[0] == ctx.sent[1]
    assert await pending_count(queue) == 0


async def test_429_forever_is_left_pending(db_pool, queue):
    ctx = make_ctx(db_pool, queue, [(429, {"ok": False, "parameters": {"retry_after": 1}})])
    mid, fields = await push(queue, Notification(1, "hi", "target", 3))
    assert await handle_notification(ctx, mid, fields) == "rate_limited"
    assert await pending_count(queue) == 1


async def test_403_marks_user_and_acks(db_pool, queue):
    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1)")
    ctx = make_ctx(db_pool, queue, [(403, {"ok": False, "description": "Forbidden: bot was blocked by the user"})])
    mid, fields = await push(queue, Notification(1, "hi", "target", 3))
    assert await handle_notification(ctx, mid, fields) == "blocked"
    assert await db_pool.fetchval("SELECT can_receive_messages FROM users WHERE chat_id = 1") is False
    assert await pending_count(queue) == 0


async def test_chat_not_found_counts_as_blocked(db_pool, queue):
    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1)")
    ctx = make_ctx(db_pool, queue, [(400, {"ok": False, "description": "Bad Request: chat not found"})])
    mid, fields = await push(queue, Notification(1, "hi", "target", 3))
    assert await handle_notification(ctx, mid, fields) == "blocked"


async def test_other_400_is_dropped(db_pool, queue):
    ctx = make_ctx(db_pool, queue, [(400, {"ok": False, "description": "Bad Request: can't parse entities"})])
    mid, fields = await push(queue, Notification(1, "<b", "target", 3))
    assert await handle_notification(ctx, mid, fields) == "error"
    assert await pending_count(queue) == 0


async def test_server_error_is_not_acked(db_pool, queue):
    ctx = make_ctx(db_pool, queue, [(502, {})])
    mid, fields = await push(queue, Notification(1, "hi", "target", 3))
    with pytest.raises(NotifierTransientError):
        await handle_notification(ctx, mid, fields)
    assert await pending_count(queue) == 1


async def test_invalid_message_is_dropped(db_pool, queue):
    ctx = make_ctx(db_pool, queue, [(200, {"ok": True})])
    await ensure_notify_group(queue)
    await queue.xadd(STREAM_NOTIFY, {"chat_id": "abc"})
    [(mid, fields)] = await read_batch(queue, "n1", stream=STREAM_NOTIFY, group=NOTIFY_GROUP, block_ms=100)
    assert await handle_notification(ctx, mid, fields) == "invalid"
    assert ctx.sent == [] and await pending_count(queue) == 0


async def test_stale_message_is_dropped_not_sent(db_pool, queue):
    # Final review: bật notifier muộn / sập lâu → không gửi dồn tin giá cũ
    import time as _time

    ctx = make_ctx(db_pool, queue, [(200, {"ok": True})])
    ctx.now = lambda: _time.time() + 7 * 3600
    mid, fields = await push(queue, Notification(1, "hi", "target", 3))
    assert await handle_notification(ctx, mid, fields) == "stale"
    assert ctx.sent == [] and await pending_count(queue) == 0


async def test_loop_touches_heartbeat(db_pool, queue, tmp_path, monkeypatch):
    # Lỗi nhỏ GĐ3: notifier cần heartbeat để liveness probe phát hiện vòng lặp bị treo
    import asyncio as _asyncio

    from app import notifier

    beat = tmp_path / "alive"
    monkeypatch.setattr(notifier, "HEARTBEAT_FILE", beat)
    ctx = make_ctx(db_pool, queue, [])
    stop = _asyncio.Event()

    async def stop_soon():
        while not beat.exists():
            await _asyncio.sleep(0.05)
        stop.set()

    await _asyncio.wait_for(_asyncio.gather(notifier.run_loop(ctx, "t", stop), stop_soon()), 15)
    assert beat.exists()
