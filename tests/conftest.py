import os
import uuid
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
    application = create_app(database_url=fresh_db_url, redis_url=redis_url)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def api_client(app_obj):
    import httpx

    transport = httpx.ASGITransport(app=app_obj)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
