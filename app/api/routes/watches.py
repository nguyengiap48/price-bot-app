"""Theo dõi giá của người dùng đã đăng nhập."""
from datetime import datetime, timezone

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Response

from app.api.deps import get_current_user, get_pool
from app.api.products import to_product_out
from app.api.schemas import WatchCreate, WatchOut, WatchUpdate
from app.config import settings
from app.products import repo as products_repo
from app.watches import repo, service

router = APIRouter(prefix="/api/watches", tags=["watches"])

NO_CONDITION_MSG = "Hãy đặt mức giá mong muốn hoặc chọn báo khi giá giảm."
PRODUCT_NOT_FOUND_MSG = "Không tìm thấy sản phẩm"
WATCH_NOT_FOUND_MSG = "Không tìm thấy theo dõi"


SHOPEE_LIMIT_MSG = "Mỗi người chỉ được theo dõi tối đa {n} sản phẩm Shopee cùng lúc."
SHOPEE_OVERLOADED_MSG = "Shopee đang quá tải, tạm thời chưa nhận theo dõi mới. Bạn thử lại sau nhé."


def limit_msg(exc: Exception | None = None) -> str:
    if isinstance(exc, service.ShopeeWatchLimitReached):
        return SHOPEE_LIMIT_MSG.format(n=settings.SHOPEE_WATCH_LIMIT)
    if isinstance(exc, service.ShopeeOverloaded):
        return SHOPEE_OVERLOADED_MSG
    return f"Bạn chỉ được theo dõi tối đa {settings.WATCH_LIMIT} sản phẩm cùng lúc."


def to_watch_out(watch: asyncpg.Record, product: asyncpg.Record) -> WatchOut:
    return WatchOut(
        id=watch["id"], product_id=watch["product_id"], target_price=watch["target_price"],
        notify_any_drop=watch["notify_any_drop"], is_active=watch["is_active"], armed=watch["armed"],
        last_notified_at=watch["last_notified_at"], created_at=watch["created_at"], product=to_product_out(product),
    )


@router.get("", response_model=list[WatchOut])
async def list_watches(user=Depends(get_current_user), pool: asyncpg.Pool = Depends(get_pool)) -> list[WatchOut]:
    return [to_watch_out(w, p) for w, p in await repo.list_watches(pool, user["chat_id"])]


@router.post("", response_model=WatchOut, status_code=201,
             responses={200: {"model": WatchOut}, 404: {"description": "Không có sản phẩm"},
                        409: {"description": "Quá giới hạn"}, 422: {"description": "Thiếu điều kiện"}})
async def create_watch(
    body: WatchCreate, response: Response, user=Depends(get_current_user), pool: asyncpg.Pool = Depends(get_pool),
) -> WatchOut:
    if body.target_price is None and not body.notify_any_drop:
        raise HTTPException(status_code=422, detail=NO_CONDITION_MSG)
    try:
        watch, product, created = await service.create_watch(
            pool, user["chat_id"], body.product_id, body.target_price, body.notify_any_drop,
            datetime.now(timezone.utc), settings.WATCH_LIMIT,
        )
    except service.ProductNotFound:
        raise HTTPException(status_code=404, detail=PRODUCT_NOT_FOUND_MSG) from None
    except service.WatchLimitReached as exc:
        raise HTTPException(status_code=409, detail=limit_msg(exc)) from None
    if not created:
        response.status_code = 200
    return to_watch_out(watch, product)


@router.patch("/{watch_id}", response_model=WatchOut,
              responses={404: {"description": "Không tìm thấy"}, 409: {"description": "Quá giới hạn"}})
async def update_watch(
    watch_id: int, body: WatchUpdate, user=Depends(get_current_user), pool: asyncpg.Pool = Depends(get_pool),
) -> WatchOut:
    current = await repo.get_watch(pool, watch_id, user["chat_id"])
    if current is None:
        raise HTTPException(status_code=404, detail=WATCH_NOT_FOUND_MSG)
    changes = {k: getattr(body, k) for k in body.model_fields_set}
    if changes.get("notify_any_drop") is None:
        changes.pop("notify_any_drop", None)
    if changes.get("is_active") is None:
        changes.pop("is_active", None)
    try:
        async with pool.acquire() as conn, conn.transaction():
            # Bật lại: khóa user rồi đếm, để hai yêu cầu song song không vượt giới hạn
            if changes.get("is_active") and not current["is_active"] and not await service.reactivate_allowed(
                    conn, user["chat_id"], current["product_id"], settings.WATCH_LIMIT):
                raise HTTPException(status_code=409, detail=limit_msg())
            watch = await repo.update_watch(conn, watch_id, user["chat_id"], changes)
    except asyncpg.CheckViolationError:
        raise HTTPException(status_code=422, detail=NO_CONDITION_MSG) from None
    except service.WatchLimitReached as exc:
        raise HTTPException(status_code=409, detail=limit_msg(exc)) from None
    if watch is None:
        raise HTTPException(status_code=404, detail=WATCH_NOT_FOUND_MSG)
    if watch["is_active"]:
        await repo.start_watching(pool, watch["product_id"], datetime.now(timezone.utc))
    product = await products_repo.get_product(pool, watch["product_id"])
    return to_watch_out(watch, product)


@router.delete("/{watch_id}", status_code=204, responses={404: {"description": "Không tìm thấy"}})
async def delete_watch(watch_id: int, user=Depends(get_current_user), pool: asyncpg.Pool = Depends(get_pool)) -> Response:
    if not await repo.delete_watch(pool, watch_id, user["chat_id"]):
        raise HTTPException(status_code=404, detail=WATCH_NOT_FOUND_MSG)
    return Response(status_code=204)
