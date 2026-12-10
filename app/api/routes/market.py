import asyncpg
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.deps import get_pool, get_redis
from app.api.market import compute_spread, get_history, get_latest_quotes
from app.api.schemas import HistoryResponse, MarketResponse, RangeKey
from app.crawlers import SUPPORTED_SYMBOLS

router = APIRouter(prefix="/api/market", tags=["market"])


@router.get("", response_model=MarketResponse)
async def market(
    pool: asyncpg.Pool = Depends(get_pool),
    redis: aioredis.Redis = Depends(get_redis),
) -> MarketResponse:
    quotes, source = await get_latest_quotes(pool, redis)
    return MarketResponse(quotes=quotes, spread_sjc_world=compute_spread(quotes), source=source)


@router.get("/{symbol}/history", response_model=HistoryResponse)
async def market_history(
    symbol: str,
    range_key: RangeKey = Query("7d", alias="range"),
    pool: asyncpg.Pool = Depends(get_pool),
) -> HistoryResponse:
    if symbol not in SUPPORTED_SYMBOLS:
        raise HTTPException(status_code=404, detail="Mã không được hỗ trợ")
    points = await get_history(pool, symbol, range_key)
    return HistoryResponse(symbol=symbol, range=range_key, points=points)
