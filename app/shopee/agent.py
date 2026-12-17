"""Nghiệp vụ máy đọc Shopee: heartbeat, giao việc (claim) và nhận kết quả.

Máy đọc kéo từng việc một. Lịch giữ bằng products.next_check_at (lease như claim_due_products),
không qua Redis stream. Job id do server ký HMAC nên không cần bảng job.
"""
import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import asyncpg
import redis.asyncio as aioredis

from app.alerts.service import record_crawl_failure, record_crawl_success
from app.config import settings
from app.products import repo as products_repo
from app.products.repo import CLAIM_LEASE
from app.queue.notify import Notification, enqueue_notification
from app.shopee.budget import shopee_watch_interval, vn_today, watched_reserve
from app.shops import AGENT_SHOPS
from app.shops.base import ProductSnapshot, normalize_list_price
from app.watches import repo as watches_repo

STALE_AFTER = timedelta(minutes=30)  # trùng ngưỡng cảnh báo ShopeeAgentOffline

logger = logging.getLogger("pricebot.agent")

BLOCKED_STATUSES = frozenset({"needs_login", "captcha"})
ADMIN_TEXT = {
    "captcha": "⚠️ Máy đọc Shopee gặp captcha. Hãy mở Chrome trên máy đọc, giải captcha, "
               "rồi bấm Tiếp tục trong extension.",
    "needs_login": "⚠️ Máy đọc Shopee bị mất đăng nhập. Hãy đăng nhập lại Shopee trên Chrome của máy đọc, "
                   "rồi bấm Tiếp tục trong extension.",
}


class InvalidJobId(ValueError):
    pass


@dataclass(frozen=True)
class ProductJob:
    id: str
    product_id: int
    url: str
    item_id: str
    kind: str = "product"


def _sign(payload: str, secret: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()[:16]


def make_job_id(kind: str, product_id: int, claimed_at: datetime, secret: str) -> str:
    payload = f"{kind}.{product_id}.{int(claimed_at.timestamp() * 1000)}"
    return f"{payload}.{_sign(payload, secret)}"


def parse_job_id(job_id: str, secret: str) -> tuple[str, int, datetime]:
    parts = job_id.split(".")
    if len(parts) != 4:
        raise InvalidJobId(job_id)
    kind, product_id, ts, sig = parts
    if not hmac.compare_digest(sig, _sign(f"{kind}.{product_id}.{ts}", secret)):
        raise InvalidJobId(job_id)
    try:
        return kind, int(product_id), datetime.fromtimestamp(int(ts) / 1000, timezone.utc)
    except ValueError as exc:
        raise InvalidJobId(job_id) from exc


def _pages_today(row: asyncpg.Record, now: datetime) -> int:
    return row["pages_today"] if row["pages_day"] == vn_today(now) else 0


async def _lock_heartbeat(conn: asyncpg.Connection) -> asyncpg.Record:
    return await conn.fetchrow("SELECT * FROM agent_heartbeats WHERE id = 1 FOR UPDATE")


async def _set_status(conn: asyncpg.Connection, queue: aioredis.Redis, prev: str, status: str) -> None:
    """Chuyển sang captcha/needs_login: báo admin đúng một lần cho mỗi lần chuyển."""
    if status not in BLOCKED_STATUSES or status == prev:
        return
    if settings.ADMIN_CHAT_ID is None:
        logger.warning("Máy đọc chuyển sang %s nhưng chưa cấu hình ADMIN_CHAT_ID", status)
        return
    await enqueue_notification(queue, Notification(settings.ADMIN_CHAT_ID, ADMIN_TEXT[status], "agent", 0))


async def record_heartbeat(
    pool: asyncpg.Pool, queue: aioredis.Redis, status: str, version: str, detail: str | None, now: datetime,
) -> dict[str, int]:
    async with pool.acquire() as conn, conn.transaction():
        row = await _lock_heartbeat(conn)
        await _set_status(conn, queue, row["status"], status)
        await conn.execute(
            "UPDATE agent_heartbeats SET last_seen_at = $1, status = $2, version = $3, detail = $4 WHERE id = 1",
            now, status, version, detail,
        )
    return {
        "min_page_gap_seconds": settings.SHOPEE_MIN_PAGE_GAP_SECONDS,
        "pages_left_today": max(0, settings.SHOPEE_DAILY_PAGE_BUDGET - _pages_today(row, now)),
    }


async def claim_job(pool: asyncpg.Pool, now: datetime) -> ProductJob | None:
    async with pool.acquire() as conn, conn.transaction():
        hb = await _lock_heartbeat(conn)
        if hb["status"] != "ok" or _pages_today(hb, now) >= settings.SHOPEE_DAILY_PAGE_BUDGET:
            return None
        gap = timedelta(seconds=settings.SHOPEE_MIN_PAGE_GAP_SECONDS)
        if hb["last_claim_at"] is not None and now - hb["last_claim_at"] < gap:
            return None
        product = await conn.fetchrow(
            """
            SELECT p.id, p.canonical_url, p.external_id,
                   EXISTS (SELECT 1 FROM watches w WHERE w.product_id = p.id AND w.is_active) AS watched
            FROM products p
            WHERE p.shop = ANY($1::text[]) AND p.next_check_at <= $2
            ORDER BY watched DESC, p.next_check_at
            LIMIT 1 FOR UPDATE OF p SKIP LOCKED
            """,
            sorted(AGENT_SHOPS), now,
        )
        if product is None:
            return None
        if not product["watched"] and not await _unwatched_allowed(conn, hb, now):
            return None
        await conn.execute("UPDATE products SET next_check_at = $2 WHERE id = $1", product["id"], now + CLAIM_LEASE)
        await conn.execute("UPDATE agent_heartbeats SET last_claim_at = $1 WHERE id = 1", now)
    return ProductJob(
        id=make_job_id("product", product["id"], now, settings.AGENT_TOKEN),
        product_id=product["id"], url=product["canonical_url"],
        item_id=product["external_id"].split(".", 1)[-1],
    )


async def _unwatched_allowed(conn: asyncpg.Connection, hb: asyncpg.Record, now: datetime) -> bool:
    """Sản phẩm chỉ xem chỉ được đọc bằng phần ngân sách dư sau khi giữ đủ cho sản phẩm đang theo dõi."""
    budget = settings.SHOPEE_DAILY_PAGE_BUDGET
    watched = await watches_repo.count_watched_products(conn, "shopee")
    interval = shopee_watch_interval(watched, budget, timedelta(seconds=settings.SHOPEE_WATCH_INTERVAL_SECONDS))
    return _pages_today(hb, now) + watched_reserve(watched, interval, now) < budget


async def stale(conn: asyncpg.Connection, now: datetime) -> bool:
    """Máy đọc mất kết nối (> 30 phút không heartbeat) hoặc đang bị chặn/tạm dừng."""
    row = await conn.fetchrow("SELECT last_seen_at, status FROM agent_heartbeats WHERE id = 1")
    if row is None or row["last_seen_at"] is None:
        return True
    return row["status"] != "ok" or now - row["last_seen_at"] > STALE_AFTER


async def _count_page(pool: asyncpg.Pool, now: datetime) -> None:
    today = vn_today(now)
    await pool.execute(
        "UPDATE agent_heartbeats SET pages_today = CASE WHEN pages_day = $1 THEN pages_today + 1 ELSE 1 END, "
        "pages_day = $1 WHERE id = 1",
        today,
    )


async def apply_result(
    pool: asyncpg.Pool, queue: aioredis.Redis, job_id: str, data: dict | None, error: str | None, now: datetime,
) -> str:
    """→ "applied" hoặc "ignored" (job đã được xử lý, nộp lại do retry, hoặc sản phẩm không còn)."""
    kind, product_id, claimed_at = parse_job_id(job_id, settings.AGENT_TOKEN)
    if kind != "product":
        raise InvalidJobId(job_id)
    product = await products_repo.get_product(pool, product_id)
    if product is None or product["shop"] not in AGENT_SHOPS:
        return "ignored"
    if product["last_checked_at"] is not None and product["last_checked_at"] >= claimed_at:
        return "ignored"
    await _count_page(pool, now)
    if data is not None:
        snap = ProductSnapshot(
            data["title"], data["price"], normalize_list_price(data["price"], data.get("list_price")),
            data["in_stock"], data.get("image_url"), None,
            pre_voucher_price=data.get("pre_voucher_price"), voucher_info=data.get("voucher_info"),
        )
        await record_crawl_success(pool, queue, product_id, snap, now)
    elif error in BLOCKED_STATUSES:
        # Không phải lỗi của sản phẩm: trả lease để làm lại khi máy đọc được gỡ chặn
        async with pool.acquire() as conn, conn.transaction():
            hb = await _lock_heartbeat(conn)
            await _set_status(conn, queue, hb["status"], error)
            await conn.execute("UPDATE agent_heartbeats SET status = $1, last_seen_at = $2 WHERE id = 1", error, now)
            await products_repo.defer_product(conn, product_id, now)
    else:
        await record_crawl_failure(pool, queue, product_id, error or "parse_error", now)
    return "applied"


async def agent_snapshot(conn: asyncpg.Connection, now: datetime) -> dict:
    """Số liệu máy đọc cho scheduler đẩy lên Pushgateway."""
    hb = await conn.fetchrow("SELECT * FROM agent_heartbeats WHERE id = 1")
    watched = await watches_repo.count_watched_products(conn, "shopee")
    interval = shopee_watch_interval(
        watched, settings.SHOPEE_DAILY_PAGE_BUDGET, timedelta(seconds=settings.SHOPEE_WATCH_INTERVAL_SECONDS))
    return {
        "last_seen": hb["last_seen_at"].timestamp() if hb["last_seen_at"] else None,
        "status": hb["status"],
        "pages_today": _pages_today(hb, now),
        "interval_seconds": interval.total_seconds(),
    }


def result_label(data: dict | None, error: str | None) -> str:
    if data is not None:
        return "ok"
    return "blocked" if error in BLOCKED_STATUSES else (error or "parse_error")
