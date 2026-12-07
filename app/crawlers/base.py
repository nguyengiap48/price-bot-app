from abc import ABC, abstractmethod
from dataclasses import dataclass, asdict


@dataclass
class PriceRecord:
    symbol: str       # Mã định danh ngắn gọn (vd: vang_sjc, xau_vnd, btc_vnd)
    name: str         # Tên hiển thị
    buy_price: int    # Giá mua vào (VND)
    sell_price: int   # Giá bán ra / Giá khớp (VND)
    unit: str         # Đơn vị (vd: VND/lượng, VND/BTC)
    source_url: str   # Link gốc để đối chiếu

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class FeedItem:
    item_id: str      # Mã duy nhất (URL hoặc ID bài đăng) để chống gửi trùng
    title: str        # Tiêu đề tin tức / công việc
    url: str          # Đường dẫn chi tiết
    category: str     # Nguồn (vd: Đồ Công Nghệ, Việc Làm IT)


class BasePriceCrawler(ABC):
    name: str = "base_price"

    @abstractmethod
    async def fetch_prices(self) -> list[PriceRecord]:
        raise NotImplementedError


class BaseFeedCrawler(ABC):
    name: str = "base_feed"

    @abstractmethod
    async def fetch_items(self) -> list[FeedItem]:
        raise NotImplementedError
