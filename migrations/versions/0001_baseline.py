"""baseline: schema hiện có của Price Bot (users, price_rules, keyword_rules, price_history)

Revision ID: 0001
Revises:
Create Date: 2026-12-09

Bản sao đóng băng của SCHEMA_SQL cũ trong app/db.py. Dùng IF NOT EXISTS để chạy an toàn
trên database production đang có dữ liệu.
"""
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            chat_id BIGINT PRIMARY KEY,
            username TEXT,
            created_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS price_rules (
            id SERIAL PRIMARY KEY,
            chat_id BIGINT NOT NULL REFERENCES users(chat_id) ON DELETE CASCADE,
            symbol TEXT NOT NULL,
            operator TEXT NOT NULL CHECK (operator IN ('<', '>')),
            threshold BIGINT NOT NULL,
            is_active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS keyword_rules (
            id SERIAL PRIMARY KEY,
            chat_id BIGINT NOT NULL REFERENCES users(chat_id) ON DELETE CASCADE,
            keyword TEXT NOT NULL,
            created_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS price_history (
            id BIGSERIAL PRIMARY KEY,
            symbol TEXT NOT NULL,
            buy_price BIGINT NOT NULL,
            sell_price BIGINT NOT NULL,
            recorded_at TIMESTAMPTZ DEFAULT NOW()
        )
        """
    )
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_price_history_symbol_time
            ON price_history(symbol, recorded_at DESC)
        """
    )


def downgrade() -> None:
    # Baseline không xóa bảng chứa dữ liệu thật.
    pass
