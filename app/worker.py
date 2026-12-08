import asyncio
import hashlib
import html
import logging
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
import time
from app.crawlers import PRICE_CRAWLERS, collect_all_feeds
from app.metrics import push_crawler_metrics
from app.config import settings
from app.db import create_db_pool, create_redis_client, cache_latest_prices
from app.crawlers import collect_all_prices, collect_all_feeds

logger = logging.getLogger("pricebot.worker")


def fmt_vnd(amount: int) -> str:
    return f"{amount:,} đ".replace(",", ".")


async def run_worker() -> None:
    settings.validate()
    logger.info("Bắt đầu phiên làm việc của Crawler Worker...")

    pool = await create_db_pool()
    redis_client = await create_redis_client()
    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    try:
        # 1. Cào toàn bộ bảng giá, lưu lịch sử PostgreSQL & cập nhật Redis Cache
        prices = []
        crawl_stats = []
        for crawler in PRICE_CRAWLERS:
            t0 = time.perf_counter()
            recs = await crawler.fetch_prices()
            elapsed = round(time.perf_counter() - t0, 3)
            prices.extend(recs)
            crawl_stats.append({
                "source": crawler.name,
                "success": 1 if len(recs) > 0 else 0,
                "items": len(recs),
                "duration": elapsed,
            })
        if prices:
            await cache_latest_prices(redis_client, [p.to_dict() for p in prices])
            async with pool.acquire() as conn:
                await conn.executemany(
                    "INSERT INTO price_history (symbol, buy_price, sell_price) VALUES ($1, $2, $3)",
                    [(p.symbol, p.buy_price, p.sell_price) for p in prices],
                )

            price_map = {p.symbol: p for p in prices}

            # 2. Kiểm tra điều kiện cảnh báo giá của người dùng
            async with pool.acquire() as conn:
                rules = await conn.fetch(
                    "SELECT id, chat_id, symbol, operator, threshold FROM price_rules WHERE is_active = TRUE"
                )

            for rule in rules:
                rec = price_map.get(rule["symbol"])
                if not rec:
                    continue

                matched = (
                    rule["operator"] == "<" and rec.sell_price < rule["threshold"]
                ) or (
                    rule["operator"] == ">" and rec.sell_price > rule["threshold"]
                )
                if not matched:
                    continue

                # Chống spam: mỗi rule chỉ báo tối đa 1 lần trong khoảng cooldown (mặc định 1 giờ)
                dedup_key = f"cooldown:price_rule:{rule['id']}"
                is_first = await redis_client.set(
                    dedup_key, "1", ex=settings.ALERT_COOLDOWN_SECONDS, nx=True
                )
                if not is_first:
                    continue

                op_str = html.escape(rule["operator"])
                safe_url = html.escape(rec.source_url, quote=True)
                msg = (
                    f"🚨 <b>CẢNH BÁO GIÁ (#{rule['id']})</b>\n\n"
                    f"• Tài sản: <b>{html.escape(rec.name)}</b> (<code>{rec.symbol}</code>)\n"
                    f"• Giá hiện tại: <b>{fmt_vnd(rec.sell_price)}</b>\n"
                    f"• Điều kiện đặt: {op_str} {fmt_vnd(rule['threshold'])}\n"
                    f"• <a href='{safe_url}'>Xem nguồn dữ liệu</a>"
                )
                try:
                    await bot.send_message(chat_id=rule["chat_id"], text=msg)
                    logger.info("Đã gửi cảnh báo giá rule #%d tới chat %d", rule["id"], rule["chat_id"])
                except Exception as exc:
                    logger.error("Lỗi gửi Telegram tới %d: %s", rule["chat_id"], exc)

        # 3. Săn tin tức công nghệ & việc làm IT theo từ khóa
        async with pool.acquire() as conn:
            kw_rules = await conn.fetch("SELECT id, chat_id, keyword FROM keyword_rules")

        if kw_rules:
            feed_items = await collect_all_feeds()
            for rule in kw_rules:
                kw = rule["keyword"].lower()
                for item in feed_items:
                    if kw not in item.title.lower():
                        continue

                    item_hash = hashlib.sha256(item.item_id.encode()).hexdigest()[:16]
                    seen_key = f"seen:feed:{rule['chat_id']}:{item_hash}"
                    # Lưu trạng thái đã gửi trong 7 ngày để không báo lại tin cũ
                    is_new = await redis_client.set(seen_key, "1", ex=604800, nx=True)
                    if not is_new:
                        continue

                    safe_item_url = html.escape(item.url, quote=True)
                    msg = (
                        f"🎯 <b>SĂN ĐƯỢC TIN MỚI [{html.escape(item.category)}]</b>\n"
                        f"Từ khóa: <code>{html.escape(kw)}</code>\n\n"
                        f"<b>{html.escape(item.title)}</b>\n"
                        f"🔗 <a href='{safe_item_url}'>Mở xem chi tiết</a>"
                    )
                    try:
                        await bot.send_message(chat_id=rule["chat_id"], text=msg)
                    except Exception as exc:
                        logger.error("Lỗi gửi tin săn được tới %d: %s", rule["chat_id"], exc)

        logger.info("Hoàn tất phiên chạy của Crawler Worker.")
        await push_crawler_metrics(crawl_stats)
    finally:
        await bot.session.close()
        await redis_client.aclose()
        await pool.close()


if __name__ == "__main__":
    asyncio.run(run_worker())
