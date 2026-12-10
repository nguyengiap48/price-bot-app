"""Stream notify:telegram: worker đẩy tin, notifier đọc và gửi Telegram với giới hạn tốc độ."""
from dataclasses import dataclass

import redis.asyncio as aioredis

from app.queue.streams import ensure_group

STREAM_NOTIFY = "notify:telegram"
NOTIFY_GROUP = "notifiers"
NOTIFY_MAXLEN = 10000


@dataclass(frozen=True)
class Notification:
    chat_id: int
    text: str
    kind: str      # target | drop | broken | unavailable
    ref_id: int    # id watch


async def enqueue_notification(r: aioredis.Redis, n: Notification) -> str:
    return await r.xadd(
        STREAM_NOTIFY,
        {"chat_id": str(n.chat_id), "text": n.text, "kind": n.kind, "ref_id": str(n.ref_id)},
        maxlen=NOTIFY_MAXLEN, approximate=True,
    )


def parse_notification(fields: dict[str, str] | None) -> Notification | None:
    fields = fields or {}
    try:
        chat_id = int(fields["chat_id"])
        ref_id = int(fields.get("ref_id") or 0)
    except (KeyError, TypeError, ValueError):
        return None
    text = fields.get("text") or ""
    if not text:
        return None
    return Notification(chat_id, text, fields.get("kind") or "", ref_id)


async def ensure_notify_group(r: aioredis.Redis) -> None:
    # Bắt đầu từ "0": tin worker đẩy trước khi notifier tạo group vẫn được gửi
    await ensure_group(r, STREAM_NOTIFY, NOTIFY_GROUP, start_id="0")
