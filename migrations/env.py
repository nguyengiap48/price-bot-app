from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import settings
from app.db_migrations import to_sqlalchemy_url

config = context.config
if config.config_file_name is not None and not config.attributes.get("database_url"):
    fileConfig(config.config_file_name)

target_metadata = None


def run_migrations_online() -> None:
    url = to_sqlalchemy_url(config.attributes.get("database_url") or settings.DATABASE_URL)
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    raise RuntimeError("Chỉ hỗ trợ chạy migration ở chế độ online.")
run_migrations_online()
