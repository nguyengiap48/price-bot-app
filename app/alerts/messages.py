"""Nội dung tin Telegram (parse_mode HTML) cho cảnh báo giá và trạng thái sản phẩm."""
import html
from typing import Literal

SHOP_NAMES = {"tiki": "Tiki", "cellphones": "CellphoneS", "fptshop": "FPT Shop", "tgdd": "Thế Giới Di Động", "shopee": "Shopee"}


def fmt_vnd(amount: int) -> str:
    return f"{amount:,} đ".replace(",", ".")


def _title(product_id: int, title: str | None) -> str:
    return html.escape(title.strip()) if title and title.strip() else f"Sản phẩm #{product_id}"


def _shop(shop: str) -> str:
    return html.escape(SHOP_NAMES.get(shop, shop))


def _with_history(lines: list[str], product_id: int, base_url: str) -> str:
    if base_url:
        lines.append(f"Lịch sử giá: {base_url}/p/{product_id}")
    return "\n".join(lines)


def price_alert_text(
    kind: Literal["target", "drop"], *, product_id: int, title: str | None, shop: str, url: str, price: int,
    prev_price: int | None, target_price: int | None, base_url: str,
) -> str:
    name = _title(product_id, title)
    link = f"{_shop(shop)}: {html.escape(url)}"
    if kind == "target":
        lines = [
            "🔔 Giá đã chạm ngưỡng!",
            f"<b>{name}</b>",
            f"Giá hiện tại: <b>{fmt_vnd(price)}</b> (ngưỡng của bạn: {fmt_vnd(target_price or 0)})",
            link,
        ]
    else:
        prev = prev_price or price
        pct = max(1, round((prev - price) * 100 / prev)) if prev else 1
        lines = [f"📉 Giá giảm {pct}%", f"<b>{name}</b>", f"{fmt_vnd(prev)} → <b>{fmt_vnd(price)}</b>", link]
    return _with_history(lines, product_id, base_url)


def status_notice_text(
    status: Literal["broken", "unavailable"], *, product_id: int, title: str | None, shop: str, base_url: str,
) -> str:
    head = f"<b>{_title(product_id, title)}</b> ({_shop(shop)})"
    if status == "broken":
        lines = ["⚠️ Tạm thời không cập nhật được giá", head,
                 "Có thể sàn vừa đổi giao diện. Hệ thống tự thử lại mỗi ngày."]
    else:
        lines = ["⚠️ Sản phẩm không còn bán", head, "Hệ thống sẽ kiểm tra lại mỗi ngày."]
    return _with_history(lines, product_id, base_url)
