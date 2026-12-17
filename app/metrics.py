import asyncio
import logging
import os
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    push_to_gateway,
    start_http_server,
)

logger = logging.getLogger("pricebot.metrics")

# --- Metrics cho Telegram Bot (chạy 24/7) ---
BOT_COMMANDS_TOTAL = Counter(
    "pricebot_commands_total",
    "Tổng số lệnh người dùng đã gọi tới Bot",
    ["command"],
)

# --- Metrics cho Product Worker (Deployment, Prometheus scrape /metrics cổng 8000) ---
PRODUCT_CRAWL_TOTAL = Counter(
    "product_crawl_total",
    "Số lần cào giá sản phẩm theo sàn và kết quả",
    ["shop", "result"],
)
PRODUCT_CRAWL_DURATION = Histogram(
    "product_crawl_duration_seconds",
    "Thời gian một lần cào giá sản phẩm (giây)",
    ["shop"],
    buckets=(0.25, 0.5, 1, 2, 5, 10, 20, 30),
)

# --- Metrics cho Notifier (Deployment, scrape /metrics cổng 8000) ---
NOTIFICATIONS_SENT_TOTAL = Counter(
    "notifications_sent_total",
    "Số lần gửi tin Telegram của notifier theo kết quả (ok|blocked|error|rate_limited|transient|invalid|stale)",
    ["result"],
)


def start_metrics_server(port: int = 8000) -> None:
    start_http_server(port)
    logger.info("Đã mở Prometheus metrics endpoint tại cổng %d", port)

# --- Metrics cho Scheduler sản phẩm (CronJob, đẩy qua Pushgateway) ---
AGENT_STATUS_VALUES = ("ok", "needs_login", "captcha", "paused", "unknown")


def scheduler_registry(
    enqueued: int, lag: int | None, health: dict[str, tuple[int, int]], agent: dict | None = None,
) -> CollectorRegistry:
    import time

    registry = CollectorRegistry()
    Gauge("product_scheduler_enqueued", "Số sản phẩm đẩy vào hàng đợi ở lần chạy gần nhất",
          registry=registry).set(enqueued)
    Gauge("product_scheduler_last_run_timestamp_seconds", "Thời điểm Unix của lần chạy scheduler gần nhất",
          registry=registry).set(time.time())
    if lag is not None:
        Gauge("crawl_queue_lag", "Số job trong crawl:products chưa giao cho worker nào",
              registry=registry).set(lag)
    # Sức khỏe từng sàn tính từ Postgres (cảnh báo ProductShopFailing dùng 2 gauge này)
    checked = Gauge("product_shop_checked", "Số sản phẩm của sàn được cào trong 6 giờ qua", ["shop"], registry=registry)
    failed = Gauge("product_shop_failed", "Số sản phẩm của sàn có lần cào gần nhất lỗi parse/tạm thời (6 giờ qua)",
                   ["shop"], registry=registry)
    for shop, (n_checked, n_failed) in health.items():
        checked.labels(shop=shop).set(n_checked)
        failed.labels(shop=shop).set(n_failed)
    if agent is not None:
        # Máy đọc Shopee (cảnh báo ShopeeAgentOffline / ShopeeAgentBlocked dùng các gauge này)
        if agent["last_seen"] is not None:
            Gauge("shopee_agent_last_seen_timestamp_seconds", "Lần cuối máy đọc Shopee gửi heartbeat (Unix)",
                  registry=registry).set(agent["last_seen"])
        status = Gauge("shopee_agent_status", "Trạng thái máy đọc Shopee (1 = trạng thái hiện tại)", ["status"],
                       registry=registry)
        for value in AGENT_STATUS_VALUES:
            status.labels(status=value).set(1 if agent["status"] == value else 0)
        Gauge("shopee_agent_pages_today", "Số trang Shopee máy đọc đã mở hôm nay (giờ VN)",
              registry=registry).set(agent["pages_today"])
        Gauge("shopee_watch_interval_seconds", "Interval thực tế giữa hai lần đọc sản phẩm Shopee đang theo dõi",
              registry=registry).set(agent["interval_seconds"])
    return registry


async def push_scheduler_metrics(
    enqueued: int, lag: int | None, health: dict[str, tuple[int, int]], agent: dict | None = None,
) -> None:
    gateway = os.getenv("PUSHGATEWAY_URL", "pushgateway:9091")
    registry = scheduler_registry(enqueued, lag, health, agent)
    try:
        await asyncio.to_thread(push_to_gateway, gateway, job="price_bot_scheduler", registry=registry)
    except Exception as exc:
        logger.warning("Không thể đẩy metric scheduler lên Pushgateway: %s", exc)


# --- Metrics cho Crawler CronJob (đẩy qua Pushgateway) ---
async def push_crawler_metrics(stats: list[dict]) -> None:
    """
    stats: danh sách dict dạng
    {"source": "gold_vn", "success": 1, "items": 2, "duration": 1.45}
    """
    gateway = os.getenv("PUSHGATEWAY_URL", "pushgateway:9091")
    registry = CollectorRegistry()

    g_success = Gauge(
        "crawler_scrape_success",
        "Trạng thái lần cào gần nhất (1 = thành công, 0 = thất bại)",
        ["source"],
        registry=registry,
    )
    g_items = Gauge(
        "crawler_items_fetched",
        "Số bản ghi cào được ở lần gần nhất",
        ["source"],
        registry=registry,
    )
    g_duration = Gauge(
        "crawler_scrape_duration_seconds",
        "Thời gian cào của từng nguồn (giây)",
        ["source"],
        registry=registry,
    )
    g_last_run = Gauge(
        "crawler_last_run_timestamp_seconds",
        "Thời điểm Unix timestamp của phiên cào gần nhất",
        registry=registry,
    )

    import time
    g_last_run.set(time.time())
    for s in stats:
        g_success.labels(source=s["source"]).set(s["success"])
        g_items.labels(source=s["source"]).set(s["items"])
        g_duration.labels(source=s["source"]).set(s["duration"])

    try:
        await asyncio.to_thread(
            push_to_gateway, gateway, job="price_bot_crawler", registry=registry
        )
        logger.info("Đã đẩy %d nhóm metric lên Pushgateway (%s).", len(stats), gateway)
    except Exception as exc:
        logger.warning("Không thể đẩy metric lên Pushgateway: %s", exc)