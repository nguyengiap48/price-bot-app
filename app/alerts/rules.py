"""Luật cảnh báo giá cho một watch (thuần, không I/O) — spec mục 6.4.

- Có ngưỡng: đang "armed" và giá <= ngưỡng → báo, tắt armed; giá lên trên ngưỡng → bật lại armed.
  Không dùng cooldown theo giờ: giá đứng yên dưới ngưỡng thì không báo lặp.
- Báo khi giảm: giá giảm ít nhất DROP_MIN_PERCENT so với lần cào trước.
- Hết hàng: không báo, giữ nguyên armed.
"""
from dataclasses import dataclass
from typing import Literal

DROP_MIN_PERCENT = 1


@dataclass(frozen=True)
class WatchDecision:
    notify: Literal["target", "drop"] | None
    armed: bool


def evaluate_watch(
    *, target_price: int | None, notify_any_drop: bool, armed: bool, prev_price: int | None, price: int,
    in_stock: bool,
) -> WatchDecision:
    if not in_stock:
        return WatchDecision(None, armed)
    notify: Literal["target", "drop"] | None = None
    if target_price is not None:
        if price <= target_price:
            if armed:
                notify = "target"
            armed = False
        else:
            armed = True
    if (notify is None and notify_any_drop and prev_price is not None
            and price * 100 <= prev_price * (100 - DROP_MIN_PERCENT)):
        notify = "drop"
    return WatchDecision(notify, armed)
