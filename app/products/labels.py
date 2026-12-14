"""Nhãn đánh giá giá (spec 6.7): Giá tốt / Nghi sale ảo / Bình thường / Chưa đủ dữ liệu."""
from datetime import datetime, timedelta
from statistics import median
from typing import Literal

PriceLabel = Literal["good", "fake_sale", "normal", "insufficient_data"]

MIN_HISTORY = timedelta(days=14)
GOOD_FACTOR = 1.02  # giá hiện tại ≤ thấp nhất 90 ngày × 1.02
RAISE_MIN = 1.10  # giá từng bị nâng ≥ 10% so với mức trước đó
DROP_FROM_PEAK = 0.97  # rồi "giảm" ít nhất 3% từ đỉnh (banner sale)


def price_label(
    current: int | None, min_90d: int | None, first_recorded_at: datetime | None, prices_30d: list[int],
    now: datetime,
) -> PriceLabel:
    """prices_30d: giá theo thời gian, phần tử đầu là giá có hiệu lực ngay trước cửa sổ 30 ngày (nếu có)."""
    if current is None or first_recorded_at is None or now - first_recorded_at < MIN_HISTORY:
        return "insufficient_data"
    # Sale ảo xét trước "giá tốt": nhãn cảnh báo về banner giảm giá, dù giá bằng mức thấp cũ
    # "Mức trước khi nâng" = trung vị các giá trước đỉnh (không lấy giá thấp nhất: một lần giảm thoáng qua
    # sẽ khiến dao động ±5% bình thường trông như "nâng giá 10%")
    for j in range(1, len(prices_30d)):
        pre = median(prices_30d[:j])
        peak = prices_30d[j]
        if peak >= pre * RAISE_MIN and current <= peak * DROP_FROM_PEAK and current >= pre:
            return "fake_sale"
    if min_90d is not None and current <= min_90d * GOOD_FACTOR:
        return "good"
    return "normal"
