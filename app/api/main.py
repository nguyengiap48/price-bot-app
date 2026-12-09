from contextlib import asynccontextmanager

from fastapi import FastAPI
from prometheus_client import CollectorRegistry
from prometheus_fastapi_instrumentator import Instrumentator

from app.db import create_db_pool, create_redis_client
from app.api.routes import health, market


def create_app(database_url: str | None = None, redis_url: str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.pool = await create_db_pool(database_url)
        application.state.redis = await create_redis_client(redis_url)
        try:
            yield
        finally:
            await application.state.redis.aclose()
            await application.state.pool.close()

    application = FastAPI(title="Price Bot API", version="1.0.0", lifespan=lifespan)
    application.include_router(health.router)
    application.include_router(market.router)

    # Registry riêng cho mỗi app để tạo nhiều app (trong test) không bị trùng metric.
    Instrumentator(registry=CollectorRegistry()).instrument(application).expose(
        application, endpoint="/metrics", include_in_schema=False
    )
    return application


app = create_app()
