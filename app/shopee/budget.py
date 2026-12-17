"""Ngân sách trang/ngày của máy đọc Shopee và interval theo dõi (thuần, không I/O)."""
from datetime import date, datetime, timedelta, timezone

WATCH_SHARE = 0.8                       # phần ngân sách dành cho sản phẩm đang được theo dõi
OVERLOAD_INTERVAL = timedelta(hours=12)  # interval giãn tới mức này: ngừng nhận watch Shopee mới
VN_TZ = timezone(timedelta(hours=7))


def shopee_watch_interval(watched_products: int, budget: int, base: timedelta) -> timedelta:
    """Interval nhỏ nhất để mọi sản phẩm đang theo dõi vừa trong WATCH_SHARE × ngân sách ngày."""
    if budget <= 0:
        return OVERLOAD_INTERVAL
    needed = timedelta(days=1) * watched_products / (WATCH_SHARE * budget)
    return max(base, needed)


def is_overloaded(interval: timedelta) -> bool:
    return interval >= OVERLOAD_INTERVAL


def vn_today(now: datetime) -> date:
    return now.astimezone(VN_TZ).date()


def watched_reserve(watched_products: int, interval: timedelta, now: datetime) -> int:
    """Số trang còn phải giữ cho sản phẩm đang theo dõi từ giờ tới hết ngày (giờ VN)."""
    if watched_products <= 0:
        return 0
    local = now.astimezone(VN_TZ)
    midnight = datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), tzinfo=VN_TZ)
    rounds = -(-(midnight - local) // interval)  # làm tròn lên
    return watched_products * rounds
