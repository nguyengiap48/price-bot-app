"""Đăng nhập bằng Telegram (và đăng nhập thử ở cụm dev), đăng xuất, thông tin người dùng."""
import time
from datetime import datetime, timezone

import asyncpg
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.api.deps import SESSION_COOKIE, get_current_user, get_pool, get_queue
from app.api.limits import client_ip, within_rate_limit
from app.api.schemas import AuthConfig, DevLoginRequest, MeOut, TelegramLoginRequest
from app.auth import repo
from app.auth.telegram import InvalidLogin, TelegramUser, verify_telegram_login
from app.config import settings

router = APIRouter(prefix="/api", tags=["auth"])

INVALID_LOGIN_MSG = "Dữ liệu đăng nhập Telegram không hợp lệ hoặc đã hết hạn."
RATE_LIMIT_MSG = "Bạn đăng nhập quá nhiều lần, vui lòng thử lại sau ít phút."


def to_me(row: asyncpg.Record) -> MeOut:
    return MeOut(chat_id=row["chat_id"], username=row["username"], first_name=row["first_name"],
                 photo_url=row["photo_url"])


async def _check_limit(request: Request, queue: aioredis.Redis) -> None:
    key = f"ratelimit:auth:{client_ip(request)}"
    if not await within_rate_limit(queue, key, settings.AUTH_LIMIT, settings.AUTH_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail=RATE_LIMIT_MSG)


async def _login(pool: asyncpg.Pool, response: Response, user: TelegramUser) -> MeOut:
    now = datetime.now(timezone.utc)
    await repo.upsert_login_user(pool, user, now)
    token = await repo.create_session(pool, user.id, now)
    response.set_cookie(
        SESSION_COOKIE, token, max_age=settings.SESSION_TTL_DAYS * 86400, httponly=True, samesite="lax",
        secure=settings.COOKIE_SECURE, path="/",
    )
    row = await pool.fetchrow("SELECT * FROM users WHERE chat_id = $1", user.id)
    return to_me(row)


@router.get("/auth/config", response_model=AuthConfig)
async def auth_config() -> AuthConfig:
    return AuthConfig(bot_username=settings.TELEGRAM_BOT_USERNAME or None, dev_login=settings.AUTH_DEV_LOGIN)


@router.post("/auth/telegram", response_model=MeOut,
             responses={401: {"description": "Chữ ký sai/hết hạn"}, 429: {"description": "Quá giới hạn"}})
async def login_telegram(
    body: TelegramLoginRequest, request: Request, response: Response,
    pool: asyncpg.Pool = Depends(get_pool), queue: aioredis.Redis = Depends(get_queue),
) -> MeOut:
    await _check_limit(request, queue)
    try:
        user = verify_telegram_login(body.model_dump(exclude_none=True), settings.BOT_TOKEN, time.time())
    except InvalidLogin:
        raise HTTPException(status_code=401, detail=INVALID_LOGIN_MSG) from None
    return await _login(pool, response, user)


@router.post("/auth/dev-login", response_model=MeOut, responses={404: {"description": "Đăng nhập thử đang tắt"}})
async def dev_login(
    body: DevLoginRequest, request: Request, response: Response,
    pool: asyncpg.Pool = Depends(get_pool), queue: aioredis.Redis = Depends(get_queue),
) -> MeOut:
    if not settings.AUTH_DEV_LOGIN:
        raise HTTPException(status_code=404, detail="Not Found")
    await _check_limit(request, queue)
    return await _login(pool, response, TelegramUser(body.chat_id, body.first_name, None, None))


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, pool: asyncpg.Pool = Depends(get_pool)) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        await repo.delete_session(pool, token)
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="lax", secure=settings.COOKIE_SECURE)
    return response


@router.get("/me", response_model=MeOut, responses={401: {"description": "Chưa đăng nhập"}})
async def me(user: asyncpg.Record = Depends(get_current_user)) -> MeOut:
    return to_me(user)
