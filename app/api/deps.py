from datetime import datetime, timezone

import asyncpg
import httpx
import redis.asyncio as aioredis
from fastapi import Depends, HTTPException, Request

from app.auth.repo import get_session_user

SESSION_COOKIE = "pb_session"
LOGIN_REQUIRED_MSG = "Bạn cần đăng nhập."


def get_pool(request: Request) -> asyncpg.Pool:
    return request.app.state.pool


def get_redis(request: Request) -> aioredis.Redis:
    return request.app.state.redis


def get_queue(request: Request) -> aioredis.Redis:
    return request.app.state.queue


def get_http(request: Request) -> httpx.AsyncClient:
    return request.app.state.http


async def get_optional_user(request: Request, pool: asyncpg.Pool = Depends(get_pool)) -> asyncpg.Record | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None
    return await get_session_user(pool, token, datetime.now(timezone.utc))


async def get_current_user(user: asyncpg.Record | None = Depends(get_optional_user)) -> asyncpg.Record:
    if user is None:
        raise HTTPException(status_code=401, detail=LOGIN_REQUIRED_MSG)
    return user
