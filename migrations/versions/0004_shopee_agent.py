"""shopee agent: giá trước voucher, voucher_info, trạng thái máy đọc

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-17

Chỉ thêm cột (cho phép NULL) và bảng: bản code đang chạy không bị ảnh hưởng khi rollout.
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE products ADD COLUMN pre_voucher_price BIGINT, ADD COLUMN voucher_info JSONB;
        ALTER TABLE product_prices ADD COLUMN pre_voucher_price BIGINT;

        CREATE TABLE agent_heartbeats (
            id SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
            last_seen_at TIMESTAMPTZ,
            status TEXT NOT NULL DEFAULT 'unknown',
            version TEXT,
            detail TEXT,
            pages_day DATE,
            pages_today INT NOT NULL DEFAULT 0,
            last_claim_at TIMESTAMPTZ
        );
        INSERT INTO agent_heartbeats (id) VALUES (1);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS agent_heartbeats;
        ALTER TABLE product_prices DROP COLUMN IF EXISTS pre_voucher_price;
        ALTER TABLE products DROP COLUMN IF EXISTS voucher_info, DROP COLUMN IF EXISTS pre_voucher_price;
        """
    )
