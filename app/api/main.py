from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from fastapi import FastAPI
from prometheus_client import CollectorRegistry, Counter
from prometheus_fastapi_instrumentator import Instrumentator

from app.config import settings
from app.db import create_db_pool
from app.api.routes import agent, auth, health, market, products, watches
from app.api.routes.agent import AgentBodyLimitMiddleware
from app.queue import create_queue_client
from app.shops.http import create_shop_client

# Redis chỉ là cache cho API: lỗi/treo phải hỏng nhanh để chuyển sang Postgres.
CACHE_TIMEOUT_SECONDS = 1.0


def create_cache_client(url: str | None = None) -> aioredis.Redis:
    """Client Redis cache của API: không ping lúc khởi động, có timeout kết nối/đọc ngắn."""
    return aioredis.from_url(
        url or settings.REDIS_URL,
        decode_responses=True,
        socket_timeout=CACHE_TIMEOUT_SECONDS,
        socket_connect_timeout=CACHE_TIMEOUT_SECONDS,
    )


def check_auth_settings(s) -> None:
    """Đăng nhập thử bằng chat_id chỉ dành cho cụm dev: mọi ENV khác "dev" (prod, production, staging…) đều bị từ chối."""
    if s.AUTH_DEV_LOGIN and s.ENV != "dev":
        raise RuntimeError(f"AUTH_DEV_LOGIN chỉ được bật khi ENV=dev (đang là {s.ENV!r})")


def create_app(
    database_url: str | None = None, redis_url: str | None = None, queue_url: str | None = None,
) -> FastAPI:
    check_auth_settings(settings)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.pool = await create_db_pool(database_url)
        application.state.redis = create_cache_client(redis_url)
        application.state.queue = create_queue_client(queue_url)
        application.state.http = create_shop_client()
        try:
            yield
        finally:
            await application.state.http.aclose()
            await application.state.queue.aclose()
            await application.state.redis.aclose()
            await application.state.pool.close()

    application = FastAPI(title="Price Bot API", version="1.0.0", lifespan=lifespan)
    application.include_router(health.router)
    application.include_router(market.router)
    application.include_router(products.router)
    application.include_router(auth.router)
    application.include_router(watches.router)
    application.include_router(agent.router)
    application.add_middleware(AgentBodyLimitMiddleware)

    # Registry riêng cho mỗi app để tạo nhiều app (trong test) không bị trùng metric.
    registry = CollectorRegistry()
    # Kết quả máy đọc Shopee: cùng tên metric với worker để dashboard gộp theo sàn
    application.state.agent_crawl_total = Counter(
        "product_crawl_total", "Số lần cào giá sản phẩm theo sàn và kết quả", ["shop", "result"], registry=registry,
    )
    Instrumentator(registry=registry).instrument(application).expose(
        application, endpoint="/metrics", include_in_schema=False
    )
    return application


app = create_app()
