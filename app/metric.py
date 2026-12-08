import asyncio
import logging
import os
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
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

def start_metrics_server(port: int = 8000) -> None:
    start_http_server(port)
    logger.info("Đã mở Prometheus metrics endpoint tại cổng %d", port)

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