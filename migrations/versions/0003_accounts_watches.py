"""accounts & watches: cột đăng nhập của users, bảng sessions và watches

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-10

Chỉ thêm cột (có mặc định) và bảng: bot cũ vẫn INSERT INTO users (chat_id, username) được.
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE users
            ADD COLUMN IF NOT EXISTS first_name TEXT,
            ADD COLUMN IF NOT EXISTS photo_url TEXT,
            ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ,
            ADD COLUMN IF NOT EXISTS can_receive_messages BOOLEAN NOT NULL DEFAULT TRUE;

        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,  -- sha256 hex của session token, không lưu token gốc
            chat_id BIGINT NOT NULL REFERENCES users(chat_id) ON DELETE CASCADE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            expires_at TIMESTAMPTZ NOT NULL
        );
        CREATE INDEX ix_sessions_expires_at ON sessions (expires_at);
        CREATE INDEX ix_sessions_chat_id ON sessions (chat_id);

        CREATE TABLE watches (
            id SERIAL PRIMARY KEY,
            chat_id BIGINT NOT NULL REFERENCES users(chat_id) ON DELETE CASCADE,
            product_id BIGINT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            target_price BIGINT CHECK (target_price IS NULL OR target_price > 0),
            notify_any_drop BOOLEAN NOT NULL DEFAULT FALSE,
            is_active BOOLEAN NOT NULL DEFAULT TRUE,
            armed BOOLEAN NOT NULL DEFAULT TRUE,
            last_notified_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (chat_id, product_id),
            CONSTRAINT ck_watches_has_condition CHECK (target_price IS NOT NULL OR notify_any_drop)
        );
        CREATE INDEX ix_watches_product_active ON watches (product_id) WHERE is_active;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS watches;
        DROP TABLE IF EXISTS sessions;
        ALTER TABLE users
            DROP COLUMN IF EXISTS can_receive_messages,
            DROP COLUMN IF EXISTS last_login_at,
            DROP COLUMN IF EXISTS photo_url,
            DROP COLUMN IF EXISTS first_name;
        """
    )
