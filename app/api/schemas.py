from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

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


class ProductStats(BaseModel):
    min_30d: int | None
    max_30d: int | None
    min_90d: int | None
    max_90d: int | None


class ProductDetail(ProductOut):
    stats: ProductStats


class ProductPricePoint(BaseModel):
    t: datetime
    price: int


class ProductHistoryResponse(BaseModel):
    product_id: int
    range: ProductRangeKey
    points: list[ProductPricePoint]
