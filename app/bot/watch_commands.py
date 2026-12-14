"""Lệnh bot /watch, /unwatch, /mywatches: tạo/xem/bỏ theo dõi giá ngay trong Telegram.

Mỗi hàm trả về chuỗi HTML (parse_mode HTML) đã escape; handler aiogram chỉ việc gửi đi.
"""
import html
import re
from dataclasses import dataclass
from datetime import datetime

import asyncpg
import httpx
import redis.asyncio as aioredis

from app.alerts.messages import fmt_vnd
from app.api.limits import within_rate_limit
from app.api.routes.products import UNSUPPORTED_MSG
from app.api.routes.watches import limit_msg
from app.config import settings
from app.products import repo as products_repo
from app.products.repo import CLAIM_LEASE
from app.queue.streams import enqueue_new_product
from app.shops import UnsupportedUrl, resolve_and_parse
from app.watches import repo as watches_repo
from app.watches.service import WatchLimitReached, create_watch

USAGE = (
    "Cú pháp: <code>/watch &lt;link&gt; [giá]</code>\n"
    "Ví dụ: <code>/watch https://tiki.vn/... 30tr</code>\n"
    "Không nhập giá thì bot báo mỗi khi giá giảm từ 1%."
)
BAD_PRICE = "Giá không hợp lệ. Ví dụ: 30000000, 30.000.000, 30tr, 500k."
RATE_LIMITED = "Bạn thêm theo dõi quá nhanh, vui lòng thử lại sau ít phút."
UNWATCH_USAGE = "Cú pháp: <code>/unwatch &lt;id&gt;</code>"

_PRICE_RE = re.compile(r"^(\d+(?:[.,]\d+)*)\s*(k|tr|triệu|trieu)?$")
_MULTIPLIER = {"k": 1_000, "tr": 1_000_000, "triệu": 1_000_000, "trieu": 1_000_000}
MAX_PRICE = 10**12


@dataclass
class BotCtx:
    pool: asyncpg.Pool
    queue: aioredis.Redis
    http: httpx.AsyncClient


def parse_price_arg(s: str) -> int | None:
    """"30000000", "30.000.000", "30,000,000", "30tr", "30.5tr", "30 triệu", "500k" → số đồng; sai → None."""
    m = _PRICE_RE.match((s or "").strip().lower())
    if not m:
        return None
    number, suffix = m.groups()
    if suffix:
        try:
            value = int(float(number.replace(",", ".")) * _MULTIPLIER[suffix])
        except ValueError:
            return None
    else:
        value = int(number.replace(".", "").replace(",", ""))
    return value if 0 < value < MAX_PRICE else None


async def ensure_chat_user(pool: asyncpg.Pool, chat_id: int, username: str | None) -> None:
    """Người dùng nhắn bot → có dòng users và bot lại được phép nhắn họ."""
    await pool.execute(
        """
        INSERT INTO users (chat_id, username) VALUES ($1, $2)
        ON CONFLICT (chat_id) DO UPDATE SET username = EXCLUDED.username, can_receive_messages = TRUE
        """,
        chat_id, username,
    )


def _product_url(product_id: int) -> str | None:
    return f"{settings.PUBLIC_BASE_URL}/p/{product_id}" if settings.PUBLIC_BASE_URL else None


async def watch_reply(ctx: BotCtx, chat_id: int, username: str | None, text: str, now: datetime) -> str:
    parts = (text or "").split(maxsplit=2)
    if len(parts) < 2:
        return USAGE
    target = None
    if len(parts) == 3:
        target = parse_price_arg(parts[2])
        if target is None:
            return BAD_PRICE
    if not await within_rate_limit(ctx.queue, f"ratelimit:botwatch:{chat_id}", settings.PRODUCT_ADD_LIMIT,
                                   settings.PRODUCT_ADD_WINDOW_SECONDS):
        return RATE_LIMITED
    try:
        parsed = await resolve_and_parse(parts[1], ctx.http)
    except UnsupportedUrl:
        return html.escape(UNSUPPORTED_MSG)
    await ensure_chat_user(ctx.pool, chat_id, username)
    product, created = await products_repo.upsert_product(ctx.pool, parsed, now)
    if created and await enqueue_new_product(ctx.queue, product["id"]):
        await products_repo.defer_product(ctx.pool, product["id"], now + CLAIM_LEASE)
    try:
        watch, product, _ = await create_watch(ctx.pool, chat_id, product["id"], target, target is None, now,
                                               settings.WATCH_LIMIT)
    except WatchLimitReached:
        return html.escape(limit_msg())
    lines = [f"✅ Đang theo dõi: <b>{html.escape(product['title'] or 'sản phẩm')}</b>"]
    lines.append(f"Báo khi giá ≤ {fmt_vnd(target)}" if target is not None else "Báo mỗi khi giá giảm từ 1%")
    if not product["title"]:
        lines.append("Bot đang lấy giá, vài phút nữa sẽ có.")
    if url := _product_url(product["id"]):
        lines.append(f"Lịch sử giá: {html.escape(url)}")
    lines.append(f"Bỏ theo dõi: /unwatch {watch['id']}")
    return "\n".join(lines)


async def unwatch_reply(ctx: BotCtx, chat_id: int, text: str) -> str:
    parts = (text or "").split()
    if len(parts) != 2 or not parts[1].lstrip("#").isdigit():
        return UNWATCH_USAGE
    watch_id = int(parts[1].lstrip("#"))
    if await watches_repo.delete_watch(ctx.pool, watch_id, chat_id):
        return f"🗑️ Đã bỏ theo dõi #{watch_id}."
    return f"❌ Không tìm thấy theo dõi #{watch_id}."


async def mywatches_reply(ctx: BotCtx, chat_id: int) -> str:
    rows = await watches_repo.list_watches(ctx.pool, chat_id)
    if not rows:
        return "Bạn chưa theo dõi sản phẩm nào. Dùng /watch &lt;link&gt; để bắt đầu."
    lines = ["<b>📋 Sản phẩm bạn đang theo dõi:</b>"]
    for w, p in rows:
        price = fmt_vnd(p["current_price"]) if p["current_price"] is not None else "chưa có giá"
        cond = f"≤ {fmt_vnd(w['target_price'])}" if w["target_price"] is not None else "báo khi giảm"
        paused = " • tạm dừng" if not w["is_active"] else ""
        lines.append(f"#{w['id']} • {html.escape(p['title'] or 'Sản phẩm')} — {price} • {cond}{paused}")
    if settings.PUBLIC_BASE_URL:
        lines.append(f"\nQuản lý: {html.escape(settings.PUBLIC_BASE_URL)}/me/watches")
    lines.append("Bỏ theo dõi: /unwatch &lt;id&gt;")
    return "\n".join(lines)
