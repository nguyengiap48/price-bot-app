"""products: bảng sản phẩm theo dõi và lịch sử giá sản phẩm

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-10

Chỉ thêm bảng mới, không đụng bảng cũ: bản code đang chạy (bot, crawler) không bị ảnh hưởng.
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE products (
            id BIGSERIAL PRIMARY KEY,
            shop TEXT NOT NULL,
            external_id TEXT NOT NULL,
            variant_id TEXT NOT NULL DEFAULT '',
            variant_label TEXT,
            canonical_url TEXT NOT NULL,
            title TEXT,
            image_url TEXT,
            current_price BIGINT,
            list_price BIGINT,
            in_stock BOOLEAN,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'active', 'unavailable', 'broken')),
            fail_count INT NOT NULL DEFAULT 0,
            last_error TEXT,
            last_checked_at TIMESTAMPTZ,
            next_check_at TIMESTAMPTZ,
            last_viewed_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            UNIQUE (shop, external_id, variant_id)
        );
        CREATE INDEX ix_products_next_check_at ON products (next_check_at);

        CREATE TABLE product_prices (
            id BIGSERIAL PRIMARY KEY,
            product_id BIGINT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
            price BIGINT NOT NULL,
            list_price BIGINT,
            in_stock BOOLEAN,
            recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX ix_product_prices_product_recorded ON product_prices (product_id, recorded_at DESC);
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS product_prices; DROP TABLE IF EXISTS products;")
