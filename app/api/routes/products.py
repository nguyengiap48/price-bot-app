from datetime import datetime, timezone

import asyncpg
import httpx
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.api.deps import get_http, get_pool, get_queue
from app.shopee import agent as shopee_agent
from app.api.products import enqueue_new_product, since_for, to_product_out, within_add_limit
from app.api.schemas import (
    AddProductRequest, ProductDetail, ProductDrop, ProductHistoryResponse, ProductOut, ProductRangeKey, ProductStats,
)
from app.config import settings
from app.products import repo
from app.products.labels import price_label
from app.products.repo import CLAIM_LEASE
from app.shops import SHORT_LINK_MSG, ShortLinkUnresolved, UnsupportedUrl, is_agent_shop, resolve_and_parse

router = APIRouter(prefix="/api/products", tags=["products"])

UNSUPPORTED_MSG = "Link chưa được hỗ trợ. Hiện hỗ trợ: Tiki, CellphoneS, FPT Shop, Thế Giới Di Động, Shopee."
RATE_LIMIT_MSG = "Bạn thêm sản phẩm quá nhanh, vui lòng thử lại sau ít phút."
NOT_FOUND_MSG = "Không tìm thấy sản phẩm"


@router.post("", response_model=ProductOut, status_code=201,
             responses={200: {"model": ProductOut}, 422: {"description": "Link không hỗ trợ"}, 429: {"description": "Quá giới hạn"}})
async def add_product(
    body: AddProductRequest,
    request: Request,
    response: Response,
    pool: asyncpg.Pool = Depends(get_pool),
    queue: aioredis.Redis = Depends(get_queue),
    http: httpx.AsyncClient = Depends(get_http),
) -> dict:
    ip = request.client.host if request.client else "unknown"
    if not await within_add_limit(queue, ip, settings.PRODUCT_ADD_LIMIT, settings.PRODUCT_ADD_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail=RATE_LIMIT_MSG)
    try:
        parsed = await resolve_and_parse(body.url, http)
    except ShortLinkUnresolved:
        raise HTTPException(status_code=422, detail=SHORT_LINK_MSG) from None
    except UnsupportedUrl:
        raise HTTPException(status_code=422, detail=UNSUPPORTED_MSG) from None
    now = datetime.now(timezone.utc)
    row, created = await repo.upsert_product(pool, parsed, now)
    if not created:
        response.status_code = 200
    elif not is_agent_shop(parsed.shop) and await enqueue_new_product(queue, row["id"]):
        # Job đã nằm trong hàng đợi: dời lịch như lease của scheduler để không bị đẩy trùng
        await repo.defer_product(pool, row["id"], now + CLAIM_LEASE)
    return to_product_out(row)


@router.get("/top-drops", response_model=list[ProductDrop])
async def top_drops(limit: int = Query(8, ge=1, le=20), pool: asyncpg.Pool = Depends(get_pool)) -> list[ProductDrop]:
    """Khai báo trước /{product_id} để không bị route đó nuốt."""
    rows = await repo.top_drops(pool, datetime.now(timezone.utc), repo.DROP_24H_MIN_PERCENT, limit)
    return [ProductDrop(product=to_product_out(r), previous_price=r["previous_price"],
                        drop_percent=float(r["drop_percent"])) for r in rows]


@router.get("/{product_id}", response_model=ProductDetail)
async def get_product(product_id: int, pool: asyncpg.Pool = Depends(get_pool)) -> ProductDetail:
    now = datetime.now(timezone.utc)
    row = await repo.get_product(pool, product_id)
    if row is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND_MSG)
    await repo.mark_viewed(pool, product_id, now)
    stats = await repo.product_stats(pool, product_id, now)
    first, prices = await repo.label_inputs(pool, product_id, now)
    label = price_label(row["current_price"], stats["min_90d"], first, prices, now)
    agent_stale = None
    if is_agent_shop(row["shop"]):
        async with pool.acquire() as conn:
            agent_stale = await shopee_agent.stale(conn, now)
    return ProductDetail(**to_product_out(row), stats=ProductStats(**stats), price_label=label, agent_stale=agent_stale)


@router.get("/{product_id}/history", response_model=ProductHistoryResponse)
async def product_history(
    product_id: int,
    range_key: ProductRangeKey = Query("30d", alias="range"),
    pool: asyncpg.Pool = Depends(get_pool),
) -> ProductHistoryResponse:
    if await repo.get_product(pool, product_id) is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND_MSG)
    rows = await repo.product_history(pool, product_id, since_for(range_key, datetime.now(timezone.utc)))
    return ProductHistoryResponse(
        product_id=product_id, range=range_key, points=[{"t": r["t"], "price": r["price"]} for r in rows],
    )
