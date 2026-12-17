"""Ghi kết quả cào và xét cảnh báo trong cùng một transaction.

Tin Telegram được XADD vào notify:telegram TRƯỚC khi commit: redis-queue lỗi → exception → rollback
(giá, armed không đổi), message cào không được ack và lần xử lý lại vẫn báo. Đổi lại, nếu commit lỗi
sau khi XADD thì có thể gửi trùng một tin (hiếm) — chấp nhận "ít nhất một lần" thay vì mất cảnh báo.
"""
import random
from collections.abc import Callable
from datetime import datetime, timedelta

import asyncpg
import redis.asyncio as aioredis

from app.alerts.messages import price_alert_text, status_notice_text
from app.alerts.rules import evaluate_watch
from app.config import settings
from app.products import repo
from app.products.schedule import WATCHED_INTERVAL, next_check_after_success
from app.shopee.budget import shopee_watch_interval
from app.shops import is_agent_shop
from app.queue.notify import Notification, enqueue_notification
from app.shops.base import ProductSnapshot
from app.watches import repo as watches_repo

NOTICE_STATUSES = ("broken", "unavailable")


async def _lock_product(conn: asyncpg.Connection, product_id: int) -> asyncpg.Record | None:
    return await conn.fetchrow(
        "SELECT id, shop, title, canonical_url, current_price, status, last_viewed_at "
        "FROM products WHERE id = $1 FOR UPDATE",
        product_id,
    )


async def record_crawl_success(
    pool: asyncpg.Pool, queue: aioredis.Redis, product_id: int, snap: ProductSnapshot, now: datetime,
    rng: Callable[[], float] = random.random,
) -> list[Notification]:
    notifications: list[Notification] = []
    async with pool.acquire() as conn, conn.transaction():
        product = await _lock_product(conn, product_id)
        if product is None:
            return []
        prev_price = product["current_price"]
        watched = await watches_repo.has_active_watch(conn, product_id)
        interval = WATCHED_INTERVAL
        if is_agent_shop(product["shop"]):
            interval = shopee_watch_interval(
                await watches_repo.count_watched_products(conn, product["shop"]),
                settings.SHOPEE_DAILY_PAGE_BUDGET, timedelta(seconds=settings.SHOPEE_WATCH_INTERVAL_SECONDS))
        next_check = next_check_after_success(now, product["last_viewed_at"], watched, rng, interval)
        await repo.record_success_locked(conn, product_id, snap, now, next_check)
        for w in await watches_repo.active_watchers(conn, product_id):
            decision = evaluate_watch(
                target_price=w["target_price"], notify_any_drop=w["notify_any_drop"], armed=w["armed"],
                prev_price=prev_price, price=snap.price, in_stock=snap.in_stock,
            )
            if decision.notify is None and decision.armed == w["armed"]:
                continue
            await conn.execute(
                "UPDATE watches SET armed = $2, last_notified_at = CASE WHEN $3 THEN $4 ELSE last_notified_at END "
                "WHERE id = $1",
                w["id"], decision.armed, decision.notify is not None, now,
            )
            if decision.notify is not None:
                text = price_alert_text(
                    decision.notify, product_id=product_id, title=snap.title or product["title"],
                    shop=product["shop"], url=product["canonical_url"], price=snap.price, prev_price=prev_price,
                    target_price=w["target_price"], base_url=settings.PUBLIC_BASE_URL,
                    pre_voucher_price=snap.pre_voucher_price, voucher_info=snap.voucher_info,
                )
                notifications.append(Notification(w["chat_id"], text, decision.notify, w["id"]))
        for n in notifications:
            await enqueue_notification(queue, n)
    return notifications


async def record_crawl_failure(
    pool: asyncpg.Pool, queue: aioredis.Redis, product_id: int, result: str, now: datetime,
) -> str:
    async with pool.acquire() as conn, conn.transaction():
        product = await _lock_product(conn, product_id)
        if product is None:
            return "skipped"
        watched = await watches_repo.has_active_watch(conn, product_id)
        status = await repo.record_failure(conn, product_id, result, now, has_active_watch=watched)
        if status in NOTICE_STATUSES and status != product["status"]:
            # Báo một lần khi chuyển sang broken/unavailable (lần lỗi sau status không đổi nên không báo lại)
            for w in await watches_repo.active_watchers(conn, product_id):
                text = status_notice_text(
                    status, product_id=product_id, title=product["title"], shop=product["shop"],
                    base_url=settings.PUBLIC_BASE_URL,
                )
                await enqueue_notification(queue, Notification(w["chat_id"], text, status, w["id"]))
    return status
