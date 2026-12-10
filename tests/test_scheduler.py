from datetime import datetime, timedelta, timezone

from app.products import repo
from app.queue.streams import STREAM_CRAWL, queue_lag
from app.scheduler import run_scheduler
from app.shops import parse_product_url

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


async def test_scheduler_enqueues_due_products_once(db_pool, queue):
    for url in ("https://tiki.vn/p-p1.html", "https://tiki.vn/p-p2.html"):
        await repo.upsert_product(db_pool, parse_product_url(url), NOW - timedelta(minutes=1))
    later, _ = await repo.upsert_product(db_pool, parse_product_url("https://tiki.vn/p-p3.html"), NOW)
    await repo.defer_product(db_pool, later["id"], NOW + timedelta(hours=1))

    assert await run_scheduler(db_pool, queue, NOW) == 2
    assert await queue_lag(queue) == 2
    assert await run_scheduler(db_pool, queue, NOW) == 0  # đã dời next_check_at (lease)
    entries = await queue.xrange(STREAM_CRAWL)
    assert {e[1]["reason"] for e in entries} == {"scheduled"}


def test_scheduler_registry_has_shop_health():
    from app.metrics import scheduler_registry

    reg = scheduler_registry(3, 1, {"tiki": (4, 2)})
    assert reg.get_sample_value("product_shop_checked", {"shop": "tiki"}) == 4
    assert reg.get_sample_value("product_shop_failed", {"shop": "tiki"}) == 2
    assert reg.get_sample_value("crawl_queue_lag") == 1
