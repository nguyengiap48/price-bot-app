"""Người dùng đăng nhập web và session (lưu trong Postgres, không dùng Redis LRU).

Các hàm nhận asyncpg Connection hoặc Pool.
"""
import hashlib
import secrets
from datetime import datetime, timedelta

import asyncpg

from app.auth.telegram import TelegramUser
from app.config import settings

Executor = asyncpg.Connection | asyncpg.Pool
SESSION_TTL = timedelta(days=settings.SESSION_TTL_DAYS)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def upsert_login_user(conn: Executor, user: TelegramUser, now: datetime) -> None:
    """chat_id của chat riêng với bot = Telegram user id: người dùng web và bot là cùng một dòng.
    Đăng nhập (widget xin quyền nhắn tin) bật lại can_receive_messages."""
    await conn.execute(
        """
        INSERT INTO users (chat_id, username, first_name, photo_url, last_login_at, can_receive_messages)
        VALUES ($1, $2, $3, $4, $5, TRUE)
        ON CONFLICT (chat_id) DO UPDATE SET
            username = COALESCE(EXCLUDED.username, users.username),
            first_name = COALESCE(EXCLUDED.first_name, users.first_name),
            photo_url = COALESCE(EXCLUDED.photo_url, users.photo_url),
            last_login_at = EXCLUDED.last_login_at,
            can_receive_messages = TRUE
        """,
        user.id, user.username, user.first_name, user.photo_url, now,
    )


async def create_session(conn: Executor, chat_id: int, now: datetime, ttl: timedelta = SESSION_TTL) -> str:
    token = secrets.token_urlsafe(32)
    await conn.execute(
        "INSERT INTO sessions (id, chat_id, created_at, expires_at) VALUES ($1, $2, $3, $4)",
        hash_token(token), chat_id, now, now + ttl,
    )
    return token


async def get_session_user(conn: Executor, token: str, now: datetime) -> asyncpg.Record | None:
    if not token:
        return None
    return await conn.fetchrow(
        """
        SELECT u.* FROM sessions s JOIN users u ON u.chat_id = s.chat_id
        WHERE s.id = $1 AND s.expires_at > $2
        """,
        hash_token(token), now,
    )


async def delete_session(conn: Executor, token: str) -> None:
    await conn.execute("DELETE FROM sessions WHERE id = $1", hash_token(token))


async def purge_expired_sessions(conn: Executor, now: datetime) -> int:
    result = await conn.execute("DELETE FROM sessions WHERE expires_at <= $1", now)
    return int(result.split()[-1])


async def set_can_receive(conn: Executor, chat_id: int, value: bool) -> None:
    await conn.execute("UPDATE users SET can_receive_messages = $2 WHERE chat_id = $1", chat_id, value)
