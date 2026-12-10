"""Giới hạn tốc độ dùng chung giữa các pod: theo sàn (cho worker) và theo IP (cho API)."""
import redis.asyncio as aioredis

# Đặt chỗ nguyên tử: trả về số mili-giây phải chờ trước khi được gửi request tới sàn.
# KEYS[1] = thời điểm rảnh kế tiếp (ms), KEYS[2] = khóa chặn khi sàn chặn bot; ARGV[1] = khoảng cách (ms)
_RESERVE_LUA = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local interval = tonumber(ARGV[1])
local block = redis.call('PTTL', KEYS[2])
if block < 0 then block = 0 end
local start = now + block
local nxt = tonumber(redis.call('GET', KEYS[1]) or '0')
if nxt > start then start = nxt end
redis.call('SET', KEYS[1], start + interval, 'PX', (start - now) + interval + 60000)
return start - now
"""

BLOCK_BASE_SECONDS = 60
BLOCK_MAX_SECONDS = 3600
BLOCK_COUNT_TTL_SECONDS = 6 * 3600


class DomainRateLimiter:
    def __init__(self, redis: aioredis.Redis, interval_seconds: float):
        self.redis = redis
        self.interval_ms = int(interval_seconds * 1000)
        self._reserve = redis.register_script(_RESERVE_LUA)

    async def reserve(self, shop: str) -> float:
        wait_ms = await self._reserve(keys=[f"ratelimit:next:{shop}", f"ratelimit:block:{shop}"], args=[self.interval_ms])
        return int(wait_ms) / 1000

    async def penalize(self, shop: str) -> float:
        """Sàn chặn bot: tạm dừng cả sàn, thời gian tăng gấp đôi mỗi lần (60s → 3600s)."""
        count_key = f"ratelimit:blockcount:{shop}"
        n = await self.redis.incr(count_key)
        await self.redis.expire(count_key, BLOCK_COUNT_TTL_SECONDS)
        seconds = min(BLOCK_BASE_SECONDS * 2 ** (n - 1), BLOCK_MAX_SECONDS)
        await self.redis.set(f"ratelimit:block:{shop}", "1", px=seconds * 1000)
        return float(seconds)


async def allow_request(redis: aioredis.Redis, key: str, limit: int, window_seconds: int) -> bool:
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, window_seconds)
    return count <= limit
