from datetime import datetime, timedelta, timezone
import pytest

from app.products.labels import price_label

NOW = datetime(2026, 12, 30, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=20)


def test_insufficient_when_history_short():
    assert price_label(100, 100, NOW - timedelta(days=13), [100], NOW) == "insufficient_data"


def test_insufficient_when_no_price_or_no_rows():
    assert price_label(None, 100, OLD, [100], NOW) == "insufficient_data"
    assert price_label(100, None, None, [], NOW) == "insufficient_data"


def test_good_within_2_percent_of_90d_low():
    assert price_label(102, 100, OLD, [110, 105, 102], NOW) == "good"
    assert price_label(103, 100, OLD, [110, 105, 103], NOW) == "normal"


def test_fake_sale_raise_then_discount_back():
    assert price_label(100, 100, OLD, [100, 120, 100], NOW) == "fake_sale"
    assert price_label(105, 100, OLD, [100, 115, 120, 105], NOW) == "fake_sale"


def test_permanent_increase_is_normal():
    assert price_label(120, 100, OLD, [100, 120, 120], NOW) == "normal"


def test_small_wiggle_is_normal():
    assert price_label(104, 98, OLD, [100, 108, 104], NOW) == "normal"


def test_real_discount_below_pre_raise_is_good():
    assert price_label(90, 90, OLD, [100, 120, 90], NOW) == "good"


@pytest.mark.parametrize("prices", [[100, 95, 100, 105, 101], [100, 96, 100, 104, 106, 102], [100, 90, 100, 97]])
def test_ordinary_swings_are_not_fake_sale(prices):
    # Final review I-1: dao động thường (mỗi bước ≤ 5%) không phải "nâng giá rồi giảm"
    assert price_label(prices[-1], 90, OLD, prices, NOW) != "fake_sale"


def test_two_step_raise_then_discount_is_fake_sale():
    assert price_label(105, 100, OLD, [100, 105, 115, 105], NOW) == "fake_sale"
