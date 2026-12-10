from app.queue.ratelimit import DomainRateLimiter, allow_request


async def test_reserve_spaces_requests_per_shop(queue):
    lim = DomainRateLimiter(queue, 2.0)
    assert await lim.reserve("tiki") == 0
    assert 1.9 <= await lim.reserve("tiki") <= 2.0
    assert await lim.reserve("tgdd") == 0


async def test_penalize_backs_off_exponentially(queue):
    lim = DomainRateLimiter(queue, 2.0)
    assert await lim.penalize("fptshop") == 60
    assert await lim.reserve("fptshop") >= 59
    assert await lim.penalize("fptshop") == 120


async def test_allow_request_fixed_window(queue):
    assert [await allow_request(queue, "k", 3, 60) for _ in range(4)] == [True, True, True, False]
