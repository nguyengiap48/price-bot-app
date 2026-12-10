"""Đọc dữ liệu có cấu trúc schema.org (JSON-LD) nhúng trong trang sản phẩm."""
import json
import re

_SCRIPT_RE = re.compile(
    r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)


def extract_jsonld(html: str) -> list[dict]:
    items: list[dict] = []
    for match in _SCRIPT_RE.finditer(html):
        try:
            data = json.loads(match.group(1))
        except ValueError:
            continue
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict):
                items.append(item)
    return items


def find_by_type(items: list[dict], type_name: str) -> dict | None:
    for item in items:
        t = item.get("@type")
        if t == type_name or (isinstance(t, list) and type_name in t):
            return item
    return None


_MONEY_RE = re.compile(r"\d{1,3}(?:[.,]\d{3})+")


def parse_vnd(value: object) -> int | None:
    """33990000, "33990000", "34.990.000đ" → int; không có chữ số → None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        value = value.strip()
        # Số thập phân kiểu "33990000.00" (không phải dấu chấm phân cách nghìn 3 chữ số)
        if re.fullmatch(r"\d+\.(\d{1,2}|\d{4,})", value):
            return int(float(value))
        # Văn bản có nhiều số ("Giảm 8% còn 31.990.000đ"): lấy số tiền đầu tiên có phân cách nghìn
        token = _MONEY_RE.search(value)
        if token:
            return int(re.sub(r"\D", "", token.group(0)))
        digits = re.sub(r"\D", "", value)
        return int(digits) if digits else None
    return None


def is_in_stock(availability: str | None) -> bool:
    return bool(availability) and availability.rstrip("/").endswith(("InStock", "LimitedAvailability"))


def first_image(image: object) -> str | None:
    if isinstance(image, str):
        return image or None
    if isinstance(image, dict):
        return image.get("url") or image.get("contentUrl")
    if isinstance(image, list) and image:
        return first_image(image[0])
    return None
