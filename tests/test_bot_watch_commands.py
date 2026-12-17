from datetime import datetime, timezone

import httpx
import pytest

from app.bot.watch_commands import BotCtx, mywatches_reply, parse_price_arg, unwatch_reply, watch_reply
from app.config import settings
from app.queue import create_queue_client
from app.queue.streams import STREAM_CRAWL

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
TIKI = "https://tiki.vn/apple-iphone-17-pro-p278628812.html?spid=278630772"
TIKI2 = "https://tiki.vn/may-b-p111.html"


def _http():
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(404)))


@pytest.fixture
async def ctx(db_pool, queue):
    async with _http() as http:
        yield BotCtx(pool=db_pool, queue=queue, http=http)


@pytest.mark.parametrize("raw,expected", [
    ("30tr", 30_000_000), ("30.5tr", 30_500_000), ("30 triệu", 30_000_000), ("500k", 500_000),
    ("30.000.000", 30_000_000), ("30,000,000", 30_000_000), ("30000000", 30_000_000),
    ("abc", None), ("0", None), ("-5", None), ("", None),
    # Final review I-3: không làm tròn xuống 1 đ; M-1: "30.5" không phải 305 đ
    ("8.2tr", 8_200_000), ("4.1tr", 4_100_000), ("1.1k", 1_100), ("30.5", None), ("1,5", None), ("1.2345", None),
])
def test_parse_price_arg(raw, expected):
    assert parse_price_arg(raw) == expected


async def test_watch_creates_product_and_watch(ctx, db_pool, queue):
    reply = await watch_reply(ctx, 1, "an", f"/watch {TIKI} 30tr", NOW)
    assert "✅" in reply and "30.000.000 đ" in reply and "/unwatch" in reply
    row = await db_pool.fetchrow("SELECT target_price, notify_any_drop FROM watches WHERE chat_id = 1")
    assert (row["target_price"], row["notify_any_drop"]) == (30_000_000, False)
    assert await queue.xlen(STREAM_CRAWL) == 1


async def test_watch_without_price_notifies_any_drop(ctx, db_pool):
    reply = await watch_reply(ctx, 1, None, f"/watch {TIKI}", NOW)
    assert "giảm từ 1%" in reply
    row = await db_pool.fetchrow("SELECT target_price, notify_any_drop FROM watches WHERE chat_id = 1")
    assert (row["target_price"], row["notify_any_drop"]) == (None, True)


async def test_watch_usage_without_args(ctx):
    assert "Cú pháp" in await watch_reply(ctx, 1, None, "/watch", NOW)


async def test_watch_unsupported_link(ctx, db_pool):
    reply = await watch_reply(ctx, 1, None, "/watch https://www.lazada.vn/products/x-i1.html", NOW)
    assert reply.startswith("Link chưa được hỗ trợ")
    assert await db_pool.fetchval("SELECT count(*) FROM watches") == 0


async def test_watch_bad_price(ctx, db_pool):
    reply = await watch_reply(ctx, 1, None, f"/watch {TIKI} abc", NOW)
    assert reply.startswith("Giá không hợp lệ")
    assert await db_pool.fetchval("SELECT count(*) FROM watches") == 0


async def test_watch_limit(ctx, monkeypatch):
    monkeypatch.setattr(settings, "WATCH_LIMIT", 1)
    await watch_reply(ctx, 1, None, f"/watch {TIKI}", NOW)
    reply = await watch_reply(ctx, 1, None, f"/watch {TIKI2}", NOW)
    assert reply == "Bạn chỉ được theo dõi tối đa 1 sản phẩm cùng lúc."


async def test_watch_queue_down_still_creates_watch(db_pool):
    down = create_queue_client("redis://localhost:1/0", socket_timeout=0.5)
    async with _http() as http:
        reply = await watch_reply(BotCtx(pool=db_pool, queue=down, http=http), 1, None, f"/watch {TIKI}", NOW)
    await down.aclose()
    assert "✅" in reply
    assert await db_pool.fetchval("SELECT count(*) FROM watches") == 1


async def test_mywatches_lists_and_escapes_title(ctx, db_pool):
    assert "chưa theo dõi" in await mywatches_reply(ctx, 1)
    await watch_reply(ctx, 1, None, f"/watch {TIKI} 30tr", NOW)
    await db_pool.execute("UPDATE products SET title = '<b>X & Y</b>', current_price = 31000000")
    reply = await mywatches_reply(ctx, 1)
    assert "&lt;b&gt;X &amp; Y&lt;/b&gt;" in reply and "31.000.000 đ" in reply and "≤ 30.000.000 đ" in reply


async def test_unwatch(ctx, db_pool):
    await watch_reply(ctx, 1, None, f"/watch {TIKI}", NOW)
    wid = await db_pool.fetchval("SELECT id FROM watches")
    assert await unwatch_reply(ctx, 2, f"/unwatch {wid}") == f"❌ Không tìm thấy theo dõi #{wid}."
    assert (await unwatch_reply(ctx, 1, "/unwatch x")).startswith("Cú pháp")
    assert await unwatch_reply(ctx, 1, f"/unwatch {wid}") == f"🗑️ Đã bỏ theo dõi #{wid}."
    assert await db_pool.fetchval("SELECT count(*) FROM watches") == 0


async def test_mywatches_fits_telegram_limit(ctx, db_pool):
    # Final review I-4: tin quá 4096 ký tự thì Telegram từ chối, người dùng không nhận được gì
    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1)")
    for i in range(40):
        pid = await db_pool.fetchval(
            "INSERT INTO products (shop, external_id, canonical_url, status, title, current_price) "
            "VALUES ('tiki', $1, $2, 'active', $3, 12345678) RETURNING id",
            str(i), f"https://tiki.vn/product-p{i}.html", "Điện thoại rất dài " * 8)
        await db_pool.execute("INSERT INTO watches (chat_id, product_id, target_price, is_active) VALUES (1, $1, 1000, $2)",
                              pid, i < 30)
    reply = await mywatches_reply(ctx, 1)
    assert len(reply) < 4096
    assert "và 15 theo dõi khác" in reply


async def test_watch_shopee_not_enqueued(ctx, db_pool, queue):
    reply = await watch_reply(ctx, 1, "an", "/watch https://shopee.vn/product/1/2 500k", NOW)
    assert "Đang theo dõi" in reply
    assert await queue.xlen(STREAM_CRAWL) == 0


async def test_watch_shopee_overloaded(ctx, db_pool, monkeypatch):
    from app.api.routes.watches import SHOPEE_OVERLOADED_MSG
    from app.config import settings
    monkeypatch.setattr(settings, "SHOPEE_DAILY_PAGE_BUDGET", 1)
    reply = await watch_reply(ctx, 1, "an", "/watch https://shopee.vn/product/1/2 500k", NOW)
    assert reply == SHOPEE_OVERLOADED_MSG
