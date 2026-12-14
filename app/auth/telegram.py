"""Kiểm chữ ký dữ liệu Telegram Login Widget.

Đặc tả: https://core.telegram.org/widgets/login#checking-authorization
data_check_string = các cặp key=value (trừ hash) sắp theo key, nối bằng \\n;
secret_key = SHA256(bot_token); hash = hex(HMAC_SHA256(secret_key, data_check_string)).
"""
import hashlib
import hmac
from collections.abc import Mapping
from dataclasses import dataclass

MAX_AUTH_AGE_SECONDS = 86400
MAX_CLOCK_SKEW_SECONDS = 300


class InvalidLogin(Exception):
    """Dữ liệu đăng nhập không hợp lệ, bị sửa hoặc đã hết hạn."""


@dataclass(frozen=True)
class TelegramUser:
    id: int
    first_name: str | None
    username: str | None
    photo_url: str | None


def _check_value(value: object) -> str:
    """Giá trị như Telegram ký (JSON): boolean là "true"/"false", không phải "True" của Python."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _opt_str(value: object) -> str | None:
    return str(value) if value is not None and str(value) != "" else None


def verify_telegram_login(
    data: Mapping[str, object], bot_token: str, now: float, max_age: int = MAX_AUTH_AGE_SECONDS,
) -> TelegramUser:
    if not bot_token:
        raise InvalidLogin("bot token chưa cấu hình")
    fields = {k: v for k, v in data.items() if v is not None}
    received = fields.pop("hash", None)
    if not isinstance(received, str) or "id" not in fields or "auth_date" not in fields:
        raise InvalidLogin("thiếu trường bắt buộc")
    check = "\n".join(f"{k}={_check_value(fields[k])}" for k in sorted(fields))
    secret = hashlib.sha256(bot_token.encode()).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received.lower()):
        raise InvalidLogin("sai chữ ký")
    try:
        auth_date = int(str(fields["auth_date"]))
        user_id = int(str(fields["id"]))
    except ValueError:
        raise InvalidLogin("auth_date/id không phải số") from None
    if now - auth_date > max_age or auth_date > now + MAX_CLOCK_SKEW_SECONDS:
        raise InvalidLogin("dữ liệu đăng nhập đã hết hạn")
    return TelegramUser(
        id=user_id,
        first_name=_opt_str(fields.get("first_name")),
        username=_opt_str(fields.get("username")),
        photo_url=_opt_str(fields.get("photo_url")),
    )
