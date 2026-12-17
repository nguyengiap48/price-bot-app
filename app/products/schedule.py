"""Quy tắc tính lần cào tiếp theo của một sản phẩm (thuần, không I/O)."""
import random
from collections.abc import Callable
from datetime import datetime, timedelta

WATCHED_INTERVAL = timedelta(hours=2)    # có ít nhất 1 watch đang bật (giai đoạn 3)
VIEWED_INTERVAL = timedelta(hours=24)    # có người xem trong VIEW_WINDOW
VIEW_WINDOW = timedelta(days=7)
JITTER = 0.10                            # ±10% để các sản phẩm không dồn cục
RETRY_BROKEN = timedelta(hours=24)       # broken/unavailable vẫn thử lại mỗi 24h
FAIL_BASE = timedelta(minutes=15)        # lỗi thường: 15', 30', 60'... tối đa 24h
BROKEN_AFTER = 5
UNAVAILABLE_AFTER_NOT_FOUND = 2


def next_check_after_success(
    now: datetime,
    last_viewed_at: datetime | None,
    has_active_watch: bool = False,
    rng: Callable[[], float] = random.random,
    watched_interval: timedelta = WATCHED_INTERVAL,
) -> datetime | None:
    if has_active_watch:
        interval = watched_interval
    elif last_viewed_at is not None and now - last_viewed_at <= VIEW_WINDOW:
        interval = VIEWED_INTERVAL
    else:
        return None  # không ai quan tâm: dừng cào cho tới khi có người xem lại
    return now + interval * (1 + (2 * rng() - 1) * JITTER)


def next_check_after_failure(
    now: datetime, fail_count: int, status: str, last_viewed_at: datetime | None,
    has_active_watch: bool = False,
) -> datetime | None:
    if status in ("broken", "unavailable"):
        viewed = last_viewed_at is not None and now - last_viewed_at <= VIEW_WINDOW
        if not has_active_watch and not viewed:
            return None  # hỏng và không ai quan tâm: dừng (mark_viewed / tạo watch sẽ cho cào lại)
        return now + RETRY_BROKEN
    delay = FAIL_BASE * (2 ** max(fail_count - 1, 0))
    return now + min(delay, RETRY_BROKEN)
