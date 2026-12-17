import os
import logging


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes")

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
)


class Settings:
    BOT_TOKEN: str = os.environ.get("BOT_TOKEN", "")
    DATABASE_URL: str = os.environ.get(
        "DATABASE_URL", "postgresql://botuser:botpassword123@postgres:5432/pricebot"
    )
    REDIS_URL: str = os.environ.get("REDIS_URL", "redis://redis:6379/0")
    ALERT_COOLDOWN_SECONDS: int = int(os.getenv("ALERT_COOLDOWN_SECONDS", "3600"))
    ENV: str = os.getenv("ENV", "dev")
    API_PORT: int = int(os.getenv("API_PORT", "8080"))
    # Redis riêng cho hàng đợi (AOF, noeviction) — khác Redis cache ở REDIS_URL
    REDIS_QUEUE_URL: str = os.getenv("REDIS_QUEUE_URL", "redis://redis-queue:6379/0")
    ADMIN_CHAT_ID: int | None = int(os.environ["ADMIN_CHAT_ID"]) if os.getenv("ADMIN_CHAT_ID", "").strip() else None
    # Lịch sự với các sàn: tối thiểu N giây giữa 2 request tới cùng một sàn
    SHOP_MIN_INTERVAL_SECONDS: float = float(os.getenv("SHOP_MIN_INTERVAL_SECONDS", "2"))
    SHOP_USER_AGENT: str = os.getenv("SHOP_USER_AGENT", "Mozilla/5.0 (compatible; PriceBot/1.0)")
    # Thế Giới Di Động hiển thị giá theo tỉnh: cố định TP.HCM (id 1027)
    TGDD_PROVINCE_ID: int = int(os.getenv("TGDD_PROVINCE_ID", "1027"))
    # Giới hạn thêm sản phẩm qua API theo IP
    PRODUCT_ADD_LIMIT: int = int(os.getenv("PRODUCT_ADD_LIMIT", "10"))
    PRODUCT_ADD_WINDOW_SECONDS: int = int(os.getenv("PRODUCT_ADD_WINDOW_SECONDS", "300"))
    # Đăng nhập web (giai đoạn 3)
    AUTH_DEV_LOGIN: bool = _env_bool("AUTH_DEV_LOGIN")  # đăng nhập thử bằng chat_id — chỉ cụm dev
    TELEGRAM_BOT_USERNAME: str = os.getenv("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")
    COOKIE_SECURE: bool = _env_bool("COOKIE_SECURE")  # bật khi có HTTPS
    SESSION_TTL_DAYS: int = int(os.getenv("SESSION_TTL_DAYS", "30"))
    AUTH_LIMIT: int = int(os.getenv("AUTH_LIMIT", "20"))
    AUTH_WINDOW_SECONDS: int = int(os.getenv("AUTH_WINDOW_SECONDS", "300"))
    WATCH_LIMIT: int = int(os.getenv("WATCH_LIMIT", "30"))
    # Máy đọc Shopee (extension Chrome); AGENT_TOKEN trống = tắt toàn bộ /api/agent/*
    AGENT_TOKEN: str = os.getenv("AGENT_TOKEN", "").strip()
    SHOPEE_DAILY_PAGE_BUDGET: int = int(os.getenv("SHOPEE_DAILY_PAGE_BUDGET", "400"))
    SHOPEE_MIN_PAGE_GAP_SECONDS: int = int(os.getenv("SHOPEE_MIN_PAGE_GAP_SECONDS", "20"))
    SHOPEE_WATCH_INTERVAL_SECONDS: int = int(os.getenv("SHOPEE_WATCH_INTERVAL_SECONDS", "10800"))
    SHOPEE_WATCH_LIMIT: int = int(os.getenv("SHOPEE_WATCH_LIMIT", "5"))
    # Địa chỉ website dùng trong tin Telegram (link "Lịch sử giá"); rỗng thì bỏ link
    PUBLIC_BASE_URL: str = os.getenv("PUBLIC_BASE_URL", "").strip().rstrip("/")
    # Giới hạn gửi Telegram của notifier
    NOTIFY_GLOBAL_PER_SECOND: float = float(os.getenv("NOTIFY_GLOBAL_PER_SECOND", "25"))
    NOTIFY_PER_CHAT_SECONDS: float = float(os.getenv("NOTIFY_PER_CHAT_SECONDS", "1"))

    def validate(self) -> None:
        if not self.BOT_TOKEN or self.BOT_TOKEN == "APP_BOT_TOKEN":
            raise RuntimeError(
                "BOT_TOKEN chưa được cấu hình hợp lệ trong Kubernetes Secret (price-bot-secret)!"
            )


settings = Settings()
