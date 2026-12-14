"""Notifier: đọc stream notify:telegram và gửi tin qua Telegram Bot API, có giới hạn tốc độ.

Chạy: python -m app.notifier  (Deployment 1 replica, strategy Recreate)
- ~25 tin/giây toàn cục, 1 tin/giây/chat (giới hạn của Telegram).
- 403 (người dùng chặn bot) / "chat not found" → users.can_receive_messages = false, bỏ tin.
- 429 → chờ retry_after rồi gửi lại đúng tin đó.
- 5xx / lỗi mạng → không ack; tin được nhận lại bằng XAUTOCLAIM.
"""
import asyncio
import logging
import os
import signal
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import asyncpg
import httpx
import redis.asyncio as aioredis

from app.auth.repo import set_can_receive
from app.config import settings
from app.db import create_db_pool
from app.metrics import NOTIFICATIONS_SENT_TOTAL, start_metrics_server
from app.queue import create_queue_client
from app.queue.notify import NOTIFY_GROUP, STREAM_NOTIFY, Notification, ensure_notify_group, parse_notification
from app.queue.streams import ack, claim_stale, read_batch

logger = logging.getLogger("pricebot.notifier")

TELEGRAM_API = "https://api.telegram.org"
DEFAULT_RETRY_AFTER = 5.0
MAX_RATE_LIMIT_RETRIES = 5
STALE_MESSAGE_MS = 60_000
# Chạm sau mỗi vòng lặp; liveness probe của pod kiểm tra file này mới hơn 2 phút
HEARTBEAT_FILE = Path(os.getenv("NOTIFIER_HEARTBEAT_FILE", "/tmp/notifier-alive"))
MAX_NOTIFY_AGE_SECONDS = 6 * 3600  # tin cũ hơn (notifier bật muộn / sập lâu) thì bỏ: giá trong tin đã lỗi thời

Outcome = Literal["ok", "blocked", "error", "rate_limited", "transient"]


class NotifierTransientError(Exception):
    """Telegram/mạng lỗi tạm thời: không ack, thử lại sau."""


class SendThrottle:
    """Khoảng cách tối thiểu giữa hai lần gửi bất kỳ và giữa hai lần gửi cùng một chat (một tiến trình)."""

    def __init__(self, global_per_second: float, per_chat_seconds: float,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._global_gap = 1.0 / global_per_second if global_per_second > 0 else 0.0
        self._chat_gap = per_chat_seconds
        self._clock = clock
        self._last_any: float | None = None
        self._last_chat: dict[int, float] = {}

    def delay_for(self, chat_id: int) -> float:
        now = self._clock()
        waits = [0.0]
        if self._last_any is not None:
            waits.append(self._last_any + self._global_gap - now)
        last = self._last_chat.get(chat_id)
        if last is not None:
            waits.append(last + self._chat_gap - now)
        return max(waits)

    def mark_sent(self, chat_id: int) -> None:
        now = self._clock()
        self._last_any = now
        self._last_chat[chat_id] = now
        if len(self._last_chat) > 10_000:  # bỏ các chat đã quá khoảng chờ để dict không phình
            self._last_chat = {c: t for c, t in self._last_chat.items() if now - t < self._chat_gap}


@dataclass(frozen=True)
class SendResult:
    outcome: Outcome
    retry_after: float | None = None


class TelegramSender:
    def __init__(self, client: httpx.AsyncClient, token: str) -> None:
        self._client = client
        self._token = token

    async def send(self, n: Notification) -> SendResult:
        url = f"{TELEGRAM_API}/bot{self._token}/sendMessage"
        payload = {"chat_id": n.chat_id, "text": n.text, "parse_mode": "HTML", "disable_web_page_preview": True}
        try:
            resp = await self._client.post(url, json=payload)
        except httpx.TransportError as exc:
            logger.warning("Lỗi mạng khi gửi Telegram: %s", exc)
            return SendResult("transient")
        if resp.status_code == 200:
            return SendResult("ok")
        try:
            body = resp.json()
        except ValueError:
            body = {}
        description = str(body.get("description", ""))
        if resp.status_code == 403 or (resp.status_code == 400 and "chat not found" in description.lower()):
            return SendResult("blocked")
        if resp.status_code == 429:
            retry_after = (body.get("parameters") or {}).get("retry_after")
            return SendResult("rate_limited", float(retry_after) if retry_after else DEFAULT_RETRY_AFTER)
        if resp.status_code >= 500:
            return SendResult("transient")
        logger.error("Telegram từ chối tin %s cho chat %s: %s %s", n.kind, n.chat_id, resp.status_code, description)
        return SendResult("error")


@dataclass
class NotifierContext:
    pool: asyncpg.Pool
    queue: aioredis.Redis
    sender: TelegramSender
    throttle: SendThrottle
    sleep: Callable[[float], Awaitable[None]] = field(default=asyncio.sleep)
    now: Callable[[], float] = field(default=time.time)


async def _ack(ctx: NotifierContext, message_id: str) -> None:
    await ack(ctx.queue, message_id, stream=STREAM_NOTIFY, group=NOTIFY_GROUP)


def _age_seconds(message_id: str, now: float) -> float:
    """ID của Redis Stream là "<ms>-<seq>": thời điểm worker đẩy tin."""
    try:
        return now - int(message_id.split("-", 1)[0]) / 1000
    except ValueError:
        return 0.0


async def handle_notification(ctx: NotifierContext, message_id: str, fields: dict[str, str]) -> str:
    n = parse_notification(fields)
    if n is None:
        logger.error("Bỏ tin không hợp lệ %s: %r", message_id, fields)
        NOTIFICATIONS_SENT_TOTAL.labels(result="invalid").inc()
        await _ack(ctx, message_id)
        return "invalid"
    if _age_seconds(message_id, ctx.now()) > MAX_NOTIFY_AGE_SECONDS:
        logger.warning("Bỏ tin %s cho chat %s vì đã quá %dh (giá đã cũ)", message_id, n.chat_id,
                       MAX_NOTIFY_AGE_SECONDS // 3600)
        NOTIFICATIONS_SENT_TOTAL.labels(result="stale").inc()
        await _ack(ctx, message_id)
        return "stale"
    for _attempt in range(MAX_RATE_LIMIT_RETRIES):
        delay = ctx.throttle.delay_for(n.chat_id)
        if delay > 0:
            await ctx.sleep(delay)
        result = await ctx.sender.send(n)
        ctx.throttle.mark_sent(n.chat_id)
        NOTIFICATIONS_SENT_TOTAL.labels(result=result.outcome).inc()
        if result.outcome == "rate_limited":
            logger.warning("Telegram 429, chờ %ss rồi gửi lại tin %s", result.retry_after, message_id)
            await ctx.sleep(result.retry_after or DEFAULT_RETRY_AFTER)
            continue
        if result.outcome == "transient":
            raise NotifierTransientError(f"gửi tin {message_id} lỗi tạm thời")
        if result.outcome == "blocked":
            logger.info("Chat %s đã chặn bot / không tồn tại: tắt gửi tin", n.chat_id)
            await set_can_receive(ctx.pool, n.chat_id, False)
        await _ack(ctx, message_id)
        return result.outcome
    # Vẫn 429 sau nhiều lần: để lại trong pending, XAUTOCLAIM nhận lại sau
    return "rate_limited"


def _heartbeat() -> None:
    try:
        HEARTBEAT_FILE.touch()
    except OSError as exc:
        logger.warning("Không ghi được heartbeat %s: %s", HEARTBEAT_FILE, exc)


async def run_loop(ctx: NotifierContext, consumer: str, stop: asyncio.Event) -> None:
    await ensure_notify_group(ctx.queue)
    while not stop.is_set():
        _heartbeat()
        try:
            messages = await claim_stale(ctx.queue, consumer, STALE_MESSAGE_MS, stream=STREAM_NOTIFY, group=NOTIFY_GROUP)
            if not messages:
                messages = await read_batch(ctx.queue, consumer, count=10, block_ms=5000,
                                            stream=STREAM_NOTIFY, group=NOTIFY_GROUP)
            for message_id, fields in messages:
                await handle_notification(ctx, message_id, fields)
        except (NotifierTransientError, aioredis.ConnectionError, aioredis.TimeoutError, OSError,
                asyncpg.PostgresError) as exc:
            logger.warning("Lỗi tạm thời (Telegram/hàng đợi/DB), thử lại sau 5s: %s", exc)
            await asyncio.sleep(5)


async def main() -> None:
    settings.validate()
    start_metrics_server(8000)
    pool = await create_db_pool()
    queue = create_queue_client(socket_timeout=10)
    client = httpx.AsyncClient(timeout=15)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows khi chạy thử cục bộ
            pass
    ctx = NotifierContext(
        pool=pool, queue=queue, sender=TelegramSender(client, settings.BOT_TOKEN),
        throttle=SendThrottle(settings.NOTIFY_GLOBAL_PER_SECOND, settings.NOTIFY_PER_CHAT_SECONDS),
    )
    consumer = os.getenv("HOSTNAME", "notifier")
    logger.info("Notifier %s bắt đầu đọc %s.", consumer, STREAM_NOTIFY)
    try:
        await run_loop(ctx, consumer, stop)
    finally:
        await client.aclose()
        await queue.aclose()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(main())
