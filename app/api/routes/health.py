import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

logger = logging.getLogger("pricebot.api.health")
router = APIRouter()

CHECK_TIMEOUT_SECONDS = 2.0


@router.get("/healthz", include_in_schema=False)
async def healthz() -> dict:
    return {"status": "ok"}


async def _check(name: str, coro) -> bool:
    try:
        await asyncio.wait_for(coro, timeout=CHECK_TIMEOUT_SECONDS)
        return True
    except Exception as exc:
        logger.warning("Kiểm tra readiness %s thất bại: %s", name, exc)
        return False


@router.get("/readyz", include_in_schema=False)
async def readyz(request: Request) -> JSONResponse:
    checks = {
        "db": await _check("db", request.app.state.pool.fetchval("SELECT 1")),
        "redis": await _check("redis", request.app.state.redis.ping()),
    }
    if all(checks.values()):
        return JSONResponse({"status": "ok"})
    return JSONResponse({"status": "fail", "checks": checks}, status_code=503)
