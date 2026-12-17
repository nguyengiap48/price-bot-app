import asyncio
import html
import logging
from datetime import datetime, timezone
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import Message
from aiogram import BaseMiddleware
import httpx
from app.metrics import BOT_COMMANDS_TOTAL, start_metrics_server
from app.config import settings
from app.db import (
    create_db_pool,
    create_redis_client,
    get_cached_prices,
    cache_latest_prices,
)
from app.crawlers import SUPPORTED_SYMBOLS, collect_all_prices
from app.bot.watch_commands import BotCtx, ensure_chat_user, mywatches_reply, unwatch_reply, watch_reply
from app.products.repo import reset_broken
from app.queue import create_queue_client
from app.shops import SHOP_CODES

logger = logging.getLogger("pricebot.bot")


def fmt_vnd(amount: int) -> str:
    return f"{amount:,} đ".replace(",", ".")
class MetricsMiddleware(BaseMiddleware):
    async def __call__(self, handler, event: Message, data):
        if event.text and event.text.startswith("/"):
            cmd = event.text.split()[0].lstrip("/").split("@")[0].lower()
            BOT_COMMANDS_TOTAL.labels(command=cmd).inc()
        return await handler(event, data)

async def ensure_user(pool, message: Message) -> None:
    """Người dùng nhắn bot (vd /start) → bot lại được phép nhắn họ: bật lại can_receive_messages."""
    username = message.from_user.username if message.from_user else None
    await ensure_chat_user(pool, message.chat.id, username)


async def admin_reset_reply(pool, sender_id: int | None, text: str, now: datetime) -> str | None:
    """/admin_reset <shop>: đặt lại sản phẩm broken của một sàn sau khi sửa parser. Chỉ ADMIN_CHAT_ID."""
    if settings.ADMIN_CHAT_ID is None or sender_id != settings.ADMIN_CHAT_ID:
        return None
    parts = (text or "").split()
    shops = "|".join(sorted(SHOP_CODES))
    if len(parts) != 2 or parts[1].lower() not in SHOP_CODES:
        return f"Cú pháp: /admin_reset <{shops}>"
    shop = parts[1].lower()
    count = await reset_broken(pool, shop, now)
    return f"Đã đặt lại {count} sản phẩm lỗi của {shop}. Scheduler sẽ cào lại trong vòng 5 phút."


async def main() -> None:
    settings.validate()
    pool = await create_db_pool()
    redis_client = await create_redis_client()
    # Lệnh /watch: đẩy job cào sản phẩm mới vào redis-queue, mở link rút gọn bằng httpx
    queue = create_queue_client()
    http = httpx.AsyncClient(timeout=10, follow_redirects=True, headers={"User-Agent": settings.SHOP_USER_AGENT})
    watch_ctx = BotCtx(pool=pool, queue=queue, http=http)

    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    start_metrics_server(8000)
    dp.message.middleware(MetricsMiddleware())
    @dp.message(CommandStart())
    @dp.message(Command("help"))
    async def cmd_start(message: Message) -> None:
        await ensure_user(pool, message)
        text = (
            "<b>🤖 Price & News Hunter Bot (K8s GitOps MVP)</b>\n\n"
            "Các lệnh sử dụng:\n"
            "• /now — Xem bảng giá vàng & thị trường ngay lập tức\n"
            "• /sources — Xem danh sách mã hỗ trợ theo dõi\n"
            "• <code>/track &lt;mã&gt; &lt;dấu&gt; &lt;giá&gt;</code> — Đặt cảnh báo giá\n"
            "   Ví dụ: <code>/track vang_sjc &lt; 95000000</code>\n"
            "• <code>/hunt &lt;từ_khóa&gt;</code> — Săn tin đồ công nghệ & việc làm IT\n"
            "   Ví dụ: <code>/hunt kubernetes</code> hoặc <code>/hunt macbook</code>\n"
            "• /list — Xem các cảnh báo bạn đang bật\n"
            "• <code>/delprice &lt;id&gt;</code> — Xóa cảnh báo giá\n"
            "• <code>/delhunt &lt;id&gt;</code> — Xóa từ khóa săn tin\n\n"
            "<b>🛒 Theo dõi giá sản phẩm</b> (Tiki, CellphoneS, FPT Shop, Thế Giới Di Động, Shopee):\n"
            "• <code>/watch &lt;link&gt; [giá]</code> — Báo khi giá ≤ mức bạn đặt\n"
            "   Ví dụ: <code>/watch https://tiki.vn/... 30tr</code> (không nhập giá: báo mỗi khi giảm từ 1%)\n"
            "• /mywatches — Sản phẩm bạn đang theo dõi\n"
            "• <code>/unwatch &lt;id&gt;</code> — Bỏ theo dõi"
        )
        await message.answer(text)

    @dp.message(Command("sources"))
    async def cmd_sources(message: Message) -> None:
        lines = ["<b>📌 Các mã tài sản hỗ trợ lệnh /track:</b>"]
        for sym, desc in SUPPORTED_SYMBOLS.items():
            lines.append(f"• <code>{sym}</code> — {html.escape(desc)}")
        lines.append(
            "\n<b>📰 Nguồn săn từ khóa (/hunt):</b>\n"
            "• Tin đồ công nghệ (VnExpress Số Hóa RSS)\n"
            "• Việc làm IT Remote (RemoteOK API)"
        )
        await message.answer("\n".join(lines))

    @dp.message(Command("now"))
    async def cmd_now(message: Message) -> None:
        await ensure_user(pool, message)
        cached = await get_cached_prices(redis_client)
        source_note = "Redis Cache"

        if not cached:
            wait_msg = await message.answer("⏳ Đang cào dữ liệu mới nhất...")
            records = await collect_all_prices()
            cached = [r.to_dict() for r in records]
            await cache_latest_prices(redis_client, cached)
            await wait_msg.delete()
            source_note = "Live Crawl"

        if not cached:
            await message.answer("⚠️ Tạm thời chưa lấy được dữ liệu từ các nguồn.")
            return

        lines = [f"<b>📊 Bảng giá cập nhật ({source_note}):</b>\n"]
        for item in cached:
            name = html.escape(item["name"])
            sym = html.escape(item["symbol"])
            buy_str = fmt_vnd(item["buy_price"])
            sell_str = fmt_vnd(item["sell_price"])
            if item["buy_price"] == item["sell_price"]:
                lines.append(f"• <b>{name}</b> (<code>{sym}</code>): {sell_str}")
            else:
                lines.append(
                    f"• <b>{name}</b> (<code>{sym}</code>)\n"
                    f"  Mua: {buy_str} | Bán: <b>{sell_str}</b>"
                )
        await message.answer("\n".join(lines))

    @dp.message(Command("track"))
    async def cmd_track(message: Message) -> None:
        await ensure_user(pool, message)
        parts = (message.text or "").split()
        if len(parts) != 4:
            await message.answer(
                "❌ Sai cú pháp! Ví dụ đúng:\n"
                "<code>/track vang_sjc &lt; 95000000</code>\n"
                "<code>/track btc_vnd &gt; 2500000000</code>"
            )
            return

        _, symbol, operator, raw_price = parts
        symbol = symbol.lower().strip()
        if symbol not in SUPPORTED_SYMBOLS:
            valid = ", ".join(SUPPORTED_SYMBOLS.keys())
            await message.answer(f"❌ Mã <code>{html.escape(symbol)}</code> chưa hỗ trợ. Hãy chọn: {valid}")
            return

        if operator not in ("<", ">"):
            await message.answer("❌ Dấu so sánh chỉ nhận <code>&lt;</code> hoặc <code>&gt;</code>.")
            return

        try:
            threshold = int(raw_price.replace(".", "").replace(",", ""))
        except ValueError:
            await message.answer("❌ Mức giá phải là số nguyên (ví dụ: <code>92000000</code>).")
            return

        async with pool.acquire() as conn:
            rule_id = await conn.fetchval(
                """
                INSERT INTO price_rules (chat_id, symbol, operator, threshold)
                VALUES ($1, $2, $3, $4)
                RETURNING id
                """,
                message.chat.id,
                symbol,
                operator,
                threshold,
            )

        op_escaped = html.escape(operator)
        await message.answer(
            f"✅ Đã tạo cảnh báo <b>#{rule_id}</b>:\n"
            f"Báo khi <code>{symbol}</code> {op_escaped} <b>{fmt_vnd(threshold)}</b>"
        )

    @dp.message(Command("hunt"))
    async def cmd_hunt(message: Message) -> None:
        await ensure_user(pool, message)
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or len(parts[1].strip()) < 2:
            await message.answer(
                "❌ Hãy nhập từ khóa cần săn (tối thiểu 2 ký tự).\n"
                "Ví dụ: <code>/hunt kubernetes</code> hoặc <code>/hunt iphone</code>"
            )
            return

        keyword = parts[1].strip().lower()
        async with pool.acquire() as conn:
            rule_id = await conn.fetchval(
                """
                INSERT INTO keyword_rules (chat_id, keyword)
                VALUES ($1, $2)
                RETURNING id
                """,
                message.chat.id,
                keyword,
            )
        await message.answer(
            f"✅ Đã bật săn tin <b>#{rule_id}</b> cho từ khóa: <code>{html.escape(keyword)}</code>"
        )

    @dp.message(Command("list"))
    async def cmd_list(message: Message) -> None:
        async with pool.acquire() as conn:
            p_rows = await conn.fetch(
                "SELECT id, symbol, operator, threshold FROM price_rules WHERE chat_id = $1 AND is_active = TRUE ORDER BY id",
                message.chat.id,
            )
            k_rows = await conn.fetch(
                "SELECT id, keyword FROM keyword_rules WHERE chat_id = $1 ORDER BY id",
                message.chat.id,
            )

        if not p_rows and not k_rows:
            await message.answer("📭 Bạn chưa có cảnh báo nào. Dùng /track hoặc /hunt để tạo mới.")
            return

        lines = ["<b>📋 Danh sách theo dõi của bạn:</b>"]
        if p_rows:
            lines.append("\n<b>💰 Cảnh báo giá:</b>")
            for r in p_rows:
                op = html.escape(r["operator"])
                lines.append(
                    f"• ID <code>{r['id']}</code>: <code>{r['symbol']}</code> {op} {fmt_vnd(r['threshold'])}"
                )
        if k_rows:
            lines.append("\n<b>🔍 Từ khóa săn tin:</b>")
            for r in k_rows:
                lines.append(f"• ID <code>{r['id']}</code>: <code>{html.escape(r['keyword'])}</code>")

        await message.answer("\n".join(lines))

    @dp.message(Command("delprice"))
    async def cmd_delprice(message: Message) -> None:
        parts = (message.text or "").split()
        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer("Cú pháp: <code>/delprice &lt;id&gt;</code>")
            return
        rule_id = int(parts[1])
        async with pool.acquire() as conn:
            res = await conn.execute(
                "DELETE FROM price_rules WHERE id = $1 AND chat_id = $2",
                rule_id,
                message.chat.id,
            )
        if res.endswith("0"):
            await message.answer("❌ Không tìm thấy cảnh báo giá mang ID này.")
        else:
            await message.answer(f"🗑️ Đã xóa cảnh báo giá #{rule_id}.")

    @dp.message(Command("delhunt"))
    async def cmd_delhunt(message: Message) -> None:
        parts = (message.text or "").split()
        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer("Cú pháp: <code>/delhunt &lt;id&gt;</code>")
            return
        rule_id = int(parts[1])
        async with pool.acquire() as conn:
            res = await conn.execute(
                "DELETE FROM keyword_rules WHERE id = $1 AND chat_id = $2",
                rule_id,
                message.chat.id,
            )
        if res.endswith("0"):
            await message.answer("❌ Không tìm thấy từ khóa săn tin mang ID này.")
        else:
            await message.answer(f"🗑️ Đã xóa từ khóa săn tin #{rule_id}.")

    @dp.message(Command("watch"))
    async def cmd_watch(message: Message) -> None:
        username = message.from_user.username if message.from_user else None
        await message.answer(
            await watch_reply(watch_ctx, message.chat.id, username, message.text or "", datetime.now(timezone.utc)),
            disable_web_page_preview=True,
        )

    @dp.message(Command("unwatch"))
    async def cmd_unwatch(message: Message) -> None:
        await message.answer(await unwatch_reply(watch_ctx, message.chat.id, message.text or ""))

    @dp.message(Command("mywatches"))
    async def cmd_mywatches(message: Message) -> None:
        await message.answer(await mywatches_reply(watch_ctx, message.chat.id), disable_web_page_preview=True)

    @dp.message(Command("admin_reset"))
    async def cmd_admin_reset(message: Message) -> None:
        sender = message.from_user.id if message.from_user else None
        reply = await admin_reset_reply(pool, sender, message.text or "", datetime.now(timezone.utc))
        if reply:
            await message.answer(html.escape(reply))

    logger.info("Khởi chạy Telegram Bot ở chế độ Long Polling...")
    await bot.delete_webhook(drop_pending_updates=True)
    try:
        await dp.start_polling(bot)
    finally:
        await redis_client.aclose()
        await queue.aclose()
        await http.aclose()
        await pool.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
