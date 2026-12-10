import asyncpg
import pytest

from app.db_migrations import to_sqlalchemy_url, upgrade_to_head

# Bản sao schema cũ (SCHEMA_SQL trước khi chuyển sang Alembic) để giả lập DB production đang chạy.
LEGACY_SQL = """
CREATE TABLE IF NOT EXISTS users (
    chat_id BIGINT PRIMARY KEY,
    username TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS price_rules (
    id SERIAL PRIMARY KEY,
    chat_id BIGINT NOT NULL REFERENCES users(chat_id) ON DELETE CASCADE,
    symbol TEXT NOT NULL,
    operator TEXT NOT NULL CHECK (operator IN ('<', '>')),
    threshold BIGINT NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS keyword_rules (
    id SERIAL PRIMARY KEY,
    chat_id BIGINT NOT NULL REFERENCES users(chat_id) ON DELETE CASCADE,
    keyword TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS price_history (
    id BIGSERIAL PRIMARY KEY,
    symbol TEXT NOT NULL,
    buy_price BIGINT NOT NULL,
    sell_price BIGINT NOT NULL,
    recorded_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_price_history_symbol_time
    ON price_history(symbol, recorded_at DESC);
"""


@pytest.mark.parametrize(
    "src",
    ["postgresql://u:p@h:5432/d", "postgres://u:p@h:5432/d", "postgresql+asyncpg://u:p@h:5432/d"],
)
def test_to_sqlalchemy_url(src):
    assert to_sqlalchemy_url(src) == "postgresql+psycopg://u:p@h:5432/d"


async def _tables(url):
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public'")
        return {r["tablename"] for r in rows}
    finally:
        await conn.close()


async def test_upgrade_empty_db_creates_baseline(fresh_db_url):
    upgrade_to_head(fresh_db_url)
    assert {"users", "price_rules", "keyword_rules", "price_history", "alembic_version"} <= await _tables(fresh_db_url)


async def test_upgrade_legacy_db_keeps_data(fresh_db_url):
    conn = await asyncpg.connect(fresh_db_url)
    try:
        await conn.execute(LEGACY_SQL)
        await conn.execute("INSERT INTO price_history (symbol, buy_price, sell_price) VALUES ('vang_sjc', 1, 2)")
    finally:
        await conn.close()
    upgrade_to_head(fresh_db_url)
    upgrade_to_head(fresh_db_url)  # chạy lại không lỗi
    conn = await asyncpg.connect(fresh_db_url)
    try:
        assert await conn.fetchval("SELECT count(*) FROM price_history") == 1
        assert await conn.fetchval("SELECT version_num FROM alembic_version") == "0002"
    finally:
        await conn.close()


async def test_0002_creates_products_tables(fresh_db_url):
    upgrade_to_head(fresh_db_url)
    conn = await asyncpg.connect(fresh_db_url)
    try:
        cols = {r["column_name"] for r in await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'products'")}
        assert {"shop", "external_id", "variant_id", "status", "fail_count", "last_error",
                "next_check_at", "last_viewed_at", "current_price", "list_price", "in_stock"} <= cols
        assert await conn.fetchval("SELECT version_num FROM alembic_version") == "0002"
        idx = {r["indexname"] for r in await conn.fetch(
            "SELECT indexname FROM pg_indexes WHERE tablename IN ('products', 'product_prices')")}
        assert {"ix_products_next_check_at", "ix_product_prices_product_recorded"} <= idx
    finally:
        await conn.close()


async def test_products_unique_per_variant(fresh_db_url):
    upgrade_to_head(fresh_db_url)
    conn = await asyncpg.connect(fresh_db_url)
    try:
        sql = "INSERT INTO products (shop, external_id, variant_id, canonical_url) VALUES ('tiki', '1', $1, 'u')"
        await conn.execute(sql, "a")
        await conn.execute(sql, "b")
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(sql, "a")
    finally:
        await conn.close()
