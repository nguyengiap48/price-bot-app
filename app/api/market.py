"""Truy vấn dữ liệu thị trường (vàng/BTC) cho website từ Redis cache và bảng price_history."""
import logging
from datetime import datetime, timedelta, timezone

import asyncpg
import redis.asyncio as aioredis

from app.api.schemas import HistoryPoint, Quote
from app.crawlers import SUPPORTED_SYMBOLS
from app.db import get_cached_prices

logger = logging.getLogger("pricebot.api.market")

# range -> (khoảng thời gian lùi lại, kích thước bucket gộp điểm; None = lấy điểm thô)
RANGES: dict[str, tuple[timedelta | None, timedelta | None]] = {
    "1d": (timedelta(days=1), None),
    "7d": (timedelta(days=7), timedelta(hours=1)),
    "30d": (timedelta(days=30), timedelta(hours=4)),
    "90d": (timedelta(days=90), timedelta(hours=12)),
    "all": (None, timedelta(days=1)),
}

SJC_SYMBOL = "vang_sjc"
WORLD_GOLD_SYMBOL = "xau_vnd"


def compute_spread(quotes: list[Quote]) -> int | None:
    """Chênh lệch giá bán vàng SJC so với vàng thế giới quy đổi (VND/lượng)."""
    by_symbol = {q.symbol: q for q in quotes}
    sjc, world = by_symbol.get(SJC_SYMBOL), by_symbol.get(WORLD_GOLD_SYMBOL)
    if sjc is None or world is None:
        return None
    return sjc.sell_price - world.sell_price


async def _quotes_from_cache(redis: aioredis.Redis) -> list[Quote]:
    try:
        cached = await get_cached_prices(redis)
    except Exception as exc:
        logger.warning("Không đọc được Redis cache, chuyển sang Postgres: %s", exc)
        return []
    return [Quote.model_validate(item) for item in cached or []]


async def _quotes_from_db(pool: asyncpg.Pool) -> list[Quote]:
    rows = await pool.fetch(
        """
        SELECT DISTINCT ON (symbol) symbol, buy_price, sell_price
        FROM price_history
        ORDER BY symbol, recorded_at DESC
        """
    )
    return [
        Quote(
            symbol=r["symbol"],
            name=SUPPORTED_SYMBOLS.get(r["symbol"], r["symbol"]),
            buy_price=r["buy_price"],
            sell_price=r["sell_price"],
            unit=None,
        )
        for r in rows
    ]


async def get_latest_quotes(pool: asyncpg.Pool, redis: aioredis.Redis) -> tuple[list[Quote], str]:
    quotes = await _quotes_from_cache(redis)
    if quotes:
        return quotes, "cache"
    quotes = await _quotes_from_db(pool)
    if quotes:
        return quotes, "db"
    return [], "none"


async def get_history(pool: asyncpg.Pool, symbol: str, range_key: str) -> list[HistoryPoint]:
    lookback, bucket = RANGES[range_key]
    since = datetime.now(timezone.utc) - lookback if lookback else None
    if bucket is None:
        rows = await pool.fetch(
            """
            SELECT recorded_at AS t, buy_price AS buy, sell_price AS sell
            FROM price_history
            WHERE symbol = $1 AND ($2::timestamptz IS NULL OR recorded_at >= $2)
            ORDER BY recorded_at
            """,
            symbol,
            since,
        )
    else:
        rows = await pool.fetch(
            """
            SELECT date_bin($3::interval, recorded_at, TIMESTAMPTZ '2000-01-01') AS t,
                   ROUND(AVG(buy_price))::bigint AS buy,
                   ROUND(AVG(sell_price))::bigint AS sell
            FROM price_history
            WHERE symbol = $1 AND ($2::timestamptz IS NULL OR recorded_at >= $2)
            GROUP BY t
            ORDER BY t
            """,
            symbol,
            since,
            bucket,
        )
    return [HistoryPoint(t=r["t"], buy=r["buy"], sell=r["sell"]) for r in rows]
