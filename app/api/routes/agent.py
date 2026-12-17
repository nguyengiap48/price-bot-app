"""API cho máy đọc Shopee (extension Chrome). Xác thực bằng Bearer AGENT_TOKEN; token trống = tính năng tắt (404)."""
import hmac
from datetime import datetime, timezone

import asyncpg
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.deps import get_pool, get_queue
from app.api.schemas import AgentClaim, AgentConfig, AgentHeartbeat, AgentJob, AgentResult, AgentResultOut
from app.config import settings
from app.metrics import PRODUCT_CRAWL_TOTAL
from app.shopee import agent

MAX_BODY_BYTES = 256 * 1024
BAD_TOKEN_MSG = "Sai token máy đọc"
BAD_JOB_MSG = "job_id không hợp lệ"


async def require_agent(request: Request) -> None:
    if not settings.AGENT_TOKEN:
        raise HTTPException(status_code=404, detail="Not Found")
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.encode(), settings.AGENT_TOKEN.encode()):
        raise HTTPException(status_code=401, detail=BAD_TOKEN_MSG)


router = APIRouter(prefix="/api/agent", tags=["agent"], dependencies=[Depends(require_agent)])


class AgentBodyLimitMiddleware:
    """Chặn body quá lớn ở /api/agent/* trước khi FastAPI đọc và parse."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"].startswith("/api/agent/"):
            length = dict(scope["headers"]).get(b"content-length")
            if length is not None and length.isdigit() and int(length) > MAX_BODY_BYTES:
                await JSONResponse({"detail": "Payload quá lớn"}, status_code=413)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _now() -> datetime:
    return datetime.now(timezone.utc)


@router.post("/heartbeat", response_model=AgentConfig)
async def heartbeat(
    body: AgentHeartbeat, pool: asyncpg.Pool = Depends(get_pool), queue: aioredis.Redis = Depends(get_queue),
) -> AgentConfig:
    return AgentConfig(**await agent.record_heartbeat(pool, queue, body.status, body.version, body.detail, _now()))


@router.post("/jobs/claim", response_model=AgentClaim)
async def claim(pool: asyncpg.Pool = Depends(get_pool)) -> AgentClaim:
    job = await agent.claim_job(pool, _now())
    if job is None:
        return AgentClaim(job=None)
    return AgentClaim(job=AgentJob(id=job.id, kind="product", url=job.url, product_id=job.product_id, item_id=job.item_id))


@router.post("/jobs/result", response_model=AgentResultOut, responses={413: {"description": "Payload quá lớn"}})
async def result(
    body: AgentResult, pool: asyncpg.Pool = Depends(get_pool), queue: aioredis.Redis = Depends(get_queue),
) -> AgentResultOut:
    data = body.data.model_dump() if body.ok and body.data is not None else None
    error = None if data is not None else body.error
    try:
        status = await agent.apply_result(pool, queue, body.job_id, data, error, _now())
    except agent.InvalidJobId:
        raise HTTPException(status_code=422, detail=BAD_JOB_MSG) from None
    if status == "applied":
        PRODUCT_CRAWL_TOTAL.labels(shop="shopee", result=agent.result_label(data, error)).inc()
    return AgentResultOut(status=status)
