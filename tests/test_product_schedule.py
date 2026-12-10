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
    assert next_check_after_failure(NOW, 1, "active") == NOW + timedelta(minutes=15)
    assert next_check_after_failure(NOW, 3, "pending") == NOW + timedelta(minutes=60)
    assert next_check_after_failure(NOW, 20, "active") == NOW + timedelta(hours=24)
    assert next_check_after_failure(NOW, 5, "broken") == NOW + timedelta(hours=24)
    assert next_check_after_failure(NOW, 2, "unavailable") == NOW + timedelta(hours=24)
