"""Tiện ích chạy migration Alembic (dùng trong test và công cụ; production chạy `alembic upgrade head`)."""
from pathlib import Path

from alembic import command
from alembic.config import Config

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"

_SCHEME_PREFIXES = ("postgresql+asyncpg://", "postgresql+psycopg://", "postgresql://", "postgres://")


def to_sqlalchemy_url(database_url: str) -> str:
    """Đổi DSN của app (asyncpg) sang URL SQLAlchemy dùng driver psycopg 3."""
    for prefix in _SCHEME_PREFIXES:
        if database_url.startswith(prefix):
            return "postgresql+psycopg://" + database_url[len(prefix):]
    raise ValueError("DATABASE_URL phải bắt đầu bằng postgresql:// hoặc postgres://")


def upgrade_to_head(database_url: str) -> None:
    config = Config(str(ALEMBIC_INI))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
