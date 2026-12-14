import hashlib
import hmac
from datetime import datetime, timedelta, timezone

import pytest

from app.auth.repo import (
    create_session, get_session_user, purge_expired_sessions, set_can_receive, upsert_login_user,
)
from app.auth.telegram import InvalidLogin, TelegramUser, verify_telegram_login

BOT_TOKEN = "123:ABC"


def sign(data: dict, token: str = BOT_TOKEN) -> dict:
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret = hashlib.sha256(token.encode()).digest()
    return {**data, "hash": hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()}


NOW = 1_800_000_000.0
VALID = {"id": 42, "first_name": "An", "username": "an_vn", "photo_url": "https://t.me/i/a.jpg",
         "auth_date": int(NOW) - 60}


def test_verify_accepts_signed_data():
    assert verify_telegram_login(sign(VALID), BOT_TOKEN, NOW) == TelegramUser(42, "An", "an_vn", "https://t.me/i/a.jpg")


def test_verify_accepts_unknown_extra_fields():
    assert verify_telegram_login(sign({**VALID, "last_name": "Ng"}), BOT_TOKEN, NOW).id == 42


@pytest.mark.parametrize("mutate", [
    lambda d: {**d, "hash": "0" * 64},                       # sai hash
    lambda d: {**d, "id": 43},                               # sửa trường sau khi ký
    lambda d: {k: v for k, v in d.items() if k != "hash"},   # thiếu hash
])
def test_verify_rejects_tampered(mutate):
    with pytest.raises(InvalidLogin):
        verify_telegram_login(mutate(sign(VALID)), BOT_TOKEN, NOW)


def test_verify_rejects_old_auth_date():
    with pytest.raises(InvalidLogin):
        verify_telegram_login(sign({**VALID, "auth_date": int(NOW) - 86401}), BOT_TOKEN, NOW)


def test_verify_rejects_future_auth_date():
    with pytest.raises(InvalidLogin):
        verify_telegram_login(sign({**VALID, "auth_date": int(NOW) + 3600}), BOT_TOKEN, NOW)


def test_verify_rejects_other_bot_token():
    with pytest.raises(InvalidLogin):
        verify_telegram_login(sign(VALID, "999:XYZ"), BOT_TOKEN, NOW)


def test_verify_rejects_empty_bot_token():
    with pytest.raises(InvalidLogin):
        verify_telegram_login(sign(VALID, ""), "", NOW)


async def test_session_roundtrip_and_expiry(db_pool):
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    await upsert_login_user(db_pool, TelegramUser(42, "An", "an_vn", None), now)
    token = await create_session(db_pool, 42, now)
    assert (await get_session_user(db_pool, token, now))["first_name"] == "An"
    assert await db_pool.fetchval("SELECT count(*) FROM sessions WHERE id = $1", token) == 0  # chỉ lưu hash
    assert await get_session_user(db_pool, "khong-ton-tai", now) is None
    assert await get_session_user(db_pool, token, now + timedelta(days=31)) is None
    assert await purge_expired_sessions(db_pool, now + timedelta(days=31)) == 1


async def test_login_reenables_messages(db_pool):
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    await upsert_login_user(db_pool, TelegramUser(42, "An", None, None), now)
    await set_can_receive(db_pool, 42, False)
    await upsert_login_user(db_pool, TelegramUser(42, "An", None, None), now)
    assert await db_pool.fetchval("SELECT can_receive_messages FROM users WHERE chat_id = 42") is True


def test_bool_field_signed_as_lowercase():
    # Lỗi nhỏ GĐ3: trường boolean phải ghi "true" như Telegram ký, không phải "True" của Python
    data = {"id": 42, "auth_date": int(NOW) - 60, "allows_write_to_pm": True}
    check = f"allows_write_to_pm=true\nauth_date={data['auth_date']}\nid=42"
    secret = hashlib.sha256(BOT_TOKEN.encode()).digest()
    signed = {**data, "hash": hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()}
    assert verify_telegram_login(signed, BOT_TOKEN, NOW).id == 42
