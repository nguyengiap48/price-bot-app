import os
import uuid
from datetime import timedelta
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest
import redis.asyncio as aioredis


def _require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.skip(f"{name} chưa được đặt (xem docker-compose.test.yml)")
    return value


def _with_database(dsn: str, db_name: str) -> str:
    parts = urlsplit(dsn)
    return urlunsplit((parts.scheme, parts.netloc, f"/{db_name}", parts.query, parts.fragment))


@pytest.fixture
async def fresh_db_url():
    """DSN tới một database rỗng, tạo riêng cho từng test và xóa sau khi xong."""
    admin_dsn = _require_env("TEST_DATABASE_URL")
    db_name = f"test_{uuid.uuid4().hex}"
    admin = await asyncpg.connect(admin_dsn)
    try:
        await admin.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        await admin.close()
    try:
        yield _with_database(admin_dsn, db_name)
    finally:
        admin = await asyncpg.connect(admin_dsn)
        try:
            await admin.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')
        finally:
            await admin.close()


@pytest.fixture
async def redis_url():
    """URL Redis dành cho test; database được FLUSHDB trước khi dùng."""
    url = _require_env("TEST_REDIS_URL")
    client = aioredis.from_url(url)
    try:
        await client.flushdb()
    finally:
        await client.aclose()
    return url


@pytest.fixture
async def app_obj(fresh_db_url, redis_url):
    """Ứng dụng FastAPI đã chạy lifespan, trỏ tới DB (đã migrate) và Redis của test."""
    from app.api.main import create_app
    from app.db_migrations import upgrade_to_head

    upgrade_to_head(fresh_db_url)
    application = create_app(database_url=fresh_db_url, redis_url=redis_url, queue_url=redis_url)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def api_client(app_obj):
    import httpx

    transport = httpx.ASGITransport(app=app_obj)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
async def seed_prices(app_obj):
    """vang_sjc: 120 (2 giờ trước), 121 (1 phút trước); xau_vnd: 100 (1 phút trước)."""
    async with app_obj.state.pool.acquire() as conn:
        await conn.executemany(
            "INSERT INTO price_history (symbol, buy_price, sell_price, recorded_at) "
            "VALUES ($1, $2, $3, NOW() - $4::interval)",
            [
                ("vang_sjc", 118, 120, timedelta(hours=2)),
                ("vang_sjc", 119, 121, timedelta(minutes=1)),
                ("xau_vnd", 100, 100, timedelta(minutes=1)),
            ],
        )


@pytest.fixture
async def db_pool(fresh_db_url):
    """Pool asyncpg tới một database rỗng đã chạy toàn bộ migration."""
    from app.db_migrations import upgrade_to_head

    upgrade_to_head(fresh_db_url)
    pool = await asyncpg.create_pool(fresh_db_url, min_size=1, max_size=3)
    try:
        yield pool
    finally:
        await pool.close()


@pytest.fixture
async def queue(redis_url):
    """Client redis-queue cho test (dùng chung Redis test, đã FLUSHDB)."""
    from app.queue import create_queue_client

    client = create_queue_client(redis_url, socket_timeout=10)
    try:
        yield client
    finally:
        await client.aclose()
