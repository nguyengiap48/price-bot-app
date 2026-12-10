"""Kiểu dữ liệu và lỗi dùng chung cho adapter các sàn thương mại điện tử."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx


@dataclass(frozen=True)
class ParsedUrl:
    """Định danh một sản phẩm (đúng biến thể/seller) sau khi chuẩn hóa link."""

    shop: str
    external_id: str
    variant_id: str
    canonical_url: str


@dataclass(frozen=True)
class ProductSnapshot:
    """Giá và thông tin sản phẩm tại thời điểm cào."""

    title: str
    price: int
    list_price: int | None
    in_stock: bool
    image_url: str | None
    variant_label: str | None = None


class ShopError(Exception):
    """Lỗi khi lấy dữ liệu từ sàn, đã phân loại để worker xử lý đúng cách."""

    result = "transient"


class NotFound(ShopError):
    result = "not_found"


class Blocked(ShopError):
    result = "blocked"


class ParseError(ShopError):
    result = "parse_error"


class Transient(ShopError):
    result = "transient"


class UnsupportedUrl(ValueError):
    """Link không thuộc sàn nào được hỗ trợ, hoặc không phải link sản phẩm."""


class ShopAdapter(ABC):
    shop: str
    hosts: frozenset[str]

    @abstractmethod
    def parse_url(self, url: str) -> ParsedUrl | None:
        """Chuẩn hóa link; trả None nếu link không phải trang sản phẩm của sàn này."""

    @abstractmethod
    async def fetch(self, client: httpx.AsyncClient, product: ParsedUrl) -> ProductSnapshot:
        """Lấy giá hiện tại; ném NotFound/Blocked/ParseError/Transient khi lỗi."""


def normalize_list_price(price: int, list_price: int | None) -> int | None:
    """Giá niêm yết chỉ có nghĩa khi cao hơn giá bán (giá gạch ngang)."""
    if list_price is not None and list_price > price:
        return list_price
    return None


def bare_host(url: str) -> str:
    """Host chữ thường, bỏ tiền tố www. và m. (link mobile)."""
    host = (urlsplit(url).hostname or "").lower()
    for prefix in ("www.", "m."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host
