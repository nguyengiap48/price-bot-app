from datetime import date, datetime, timedelta, timezone

from app.shopee.budget import is_overloaded, shopee_watch_interval, vn_today

BASE = timedelta(hours=3)


def test_interval_floor():
    assert shopee_watch_interval(0, 400, BASE) == BASE
    assert shopee_watch_interval(40, 400, BASE) == BASE


def test_interval_stretches():
    assert shopee_watch_interval(80, 400, BASE) == timedelta(hours=6)
    assert is_overloaded(shopee_watch_interval(160, 400, BASE))
    assert not is_overloaded(shopee_watch_interval(159, 400, BASE))


def test_vn_today_rolls_at_17_utc():
    assert vn_today(datetime(2026, 12, 17, 16, 59, tzinfo=timezone.utc)) == date(2026, 12, 17)
    assert vn_today(datetime(2026, 12, 17, 17, 0, tzinfo=timezone.utc)) == date(2026, 12, 18)
