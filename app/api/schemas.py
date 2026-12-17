from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.products.labels import PriceLabel

RangeKey = Literal["1d", "7d", "30d", "90d", "all"]


class Quote(BaseModel):
    symbol: str
    name: str
    buy_price: int
    sell_price: int
    unit: str | None


class MarketResponse(BaseModel):
    quotes: list[Quote]
    spread_sjc_world: int | None
    source: Literal["cache", "db", "none"]


class HistoryPoint(BaseModel):
    t: datetime
    buy: int
    sell: int


class HistoryResponse(BaseModel):
    symbol: str
    range: RangeKey
    points: list[HistoryPoint]


ProductRangeKey = Literal["7d", "30d", "90d", "all"]
ProductStatus = Literal["pending", "active", "unavailable", "broken"]


class AddProductRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class ProductOut(BaseModel):
    id: int
    shop: str
    url: str
    title: str | None
    image_url: str | None
    current_price: int | None
    list_price: int | None
    in_stock: bool | None
    status: ProductStatus
    variant_label: str | None
    last_checked_at: datetime | None
    pre_voucher_price: int | None = None
    voucher_info: dict | None = None


class ProductStats(BaseModel):
    min_30d: int | None
    max_30d: int | None
    min_90d: int | None
    max_90d: int | None


class ProductDetail(ProductOut):
    stats: ProductStats
    price_label: PriceLabel


class ProductDrop(BaseModel):
    product: ProductOut
    previous_price: int
    drop_percent: float


class ProductPricePoint(BaseModel):
    t: datetime
    price: int


class ProductHistoryResponse(BaseModel):
    product_id: int
    range: ProductRangeKey
    points: list[ProductPricePoint]


class MeOut(BaseModel):
    chat_id: int
    username: str | None
    first_name: str | None
    photo_url: str | None


class AuthConfig(BaseModel):
    bot_username: str | None
    dev_login: bool


class TelegramLoginRequest(BaseModel):
    """Dữ liệu Telegram Login Widget; giữ cả trường lạ vì chữ ký phủ mọi trường."""
    model_config = ConfigDict(extra="allow")

    # Không bắt buộc ở schema: thiếu trường thì verify_telegram_login trả 401 (không phải 422)
    id: int | None = None
    auth_date: int | None = None
    hash: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    username: str | None = None
    photo_url: str | None = None


class DevLoginRequest(BaseModel):
    chat_id: int = Field(gt=0)
    first_name: str | None = Field(None, max_length=64)


class WatchCreate(BaseModel):
    product_id: int
    target_price: int | None = Field(None, gt=0, le=10**12)
    notify_any_drop: bool = False


class WatchUpdate(BaseModel):
    """Chỉ trường được gửi mới được áp dụng; gửi target_price: null để bỏ ngưỡng."""
    target_price: int | None = Field(None, gt=0, le=10**12)
    notify_any_drop: bool | None = None
    is_active: bool | None = None


class WatchOut(BaseModel):
    id: int
    product_id: int
    target_price: int | None
    notify_any_drop: bool
    is_active: bool
    armed: bool
    last_notified_at: datetime | None
    created_at: datetime
    product: ProductOut
