from datetime import datetime, timedelta, timezone

from app.products.schedule import next_check_after_failure, next_check_after_success

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


def test_viewed_recently_checks_daily():
    assert next_check_after_success(NOW, NOW - timedelta(days=1), rng=lambda: 0.5) == NOW + timedelta(hours=24)


def test_jitter_bounds():
    assert next_check_after_success(NOW, NOW, rng=lambda: 0.0) == NOW + timedelta(hours=24) * 0.9
    assert next_check_after_success(NOW, NOW, rng=lambda: 1.0) == NOW + timedelta(hours=24) * 1.1


def test_watched_checks_every_two_hours():
    assert next_check_after_success(NOW, None, has_active_watch=True, rng=lambda: 0.5) == NOW + timedelta(hours=2)


def test_not_viewed_for_a_week_stops():
    assert next_check_after_success(NOW, NOW - timedelta(days=8)) is None
    assert next_check_after_success(NOW, None) is None


def test_failure_backoff():
    assert next_check_after_failure(NOW, 1, "active", NOW) == NOW + timedelta(minutes=15)
    assert next_check_after_failure(NOW, 3, "pending", NOW) == NOW + timedelta(minutes=60)
    assert next_check_after_failure(NOW, 20, "active", NOW) == NOW + timedelta(hours=24)
    assert next_check_after_failure(NOW, 5, "broken", NOW) == NOW + timedelta(hours=24)
    assert next_check_after_failure(NOW, 2, "unavailable", NOW) == NOW + timedelta(hours=24)


def test_broken_product_nobody_views_stops():
    # Final review #2: sản phẩm hỏng không ai xem trong 7 ngày thì dừng cào (xem lại sẽ cào tiếp)
    old = NOW - timedelta(days=8)
    assert next_check_after_failure(NOW, 5, "broken", old) is None
    assert next_check_after_failure(NOW, 2, "unavailable", None) is None
    assert next_check_after_failure(NOW, 1, "pending", old) == NOW + timedelta(minutes=15)


def test_broken_but_watched_keeps_retrying():
    assert next_check_after_failure(NOW, 5, "broken", None, has_active_watch=True) == NOW + timedelta(hours=24)
    assert next_check_after_failure(NOW, 5, "broken", None) is None
