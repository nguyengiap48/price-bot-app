import os
import logging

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

    def validate(self) -> None:
        if not self.BOT_TOKEN or self.BOT_TOKEN == "APP_BOT_TOKEN":
            raise RuntimeError(
                "BOT_TOKEN chưa được cấu hình hợp lệ trong Kubernetes Secret (price-bot-secret)!"
            )


settings = Settings()
