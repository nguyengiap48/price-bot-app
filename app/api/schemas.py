from datetime import datetime
from typing import Literal

from pydantic import BaseModel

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
