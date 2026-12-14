import time

import pytest

from app.api.main import create_app
from app.config import settings
from tests.test_auth import BOT_TOKEN, sign


async def test_telegram_login_sets_cookie_and_me_works(api_client, monkeypatch):
    monkeypatch.setattr(settings, "BOT_TOKEN", BOT_TOKEN)
    r = await api_client.post("/api/auth/telegram",
                              json=sign({"id": 42, "first_name": "An", "auth_date": int(time.time())}))
    assert r.status_code == 200 and r.json()["chat_id"] == 42
    cookie = r.headers["set-cookie"].lower()
    assert "pb_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert (await api_client.get("/api/me")).json()["first_name"] == "An"


async def test_telegram_login_rejects_bad_hash(api_client, monkeypatch):
    monkeypatch.setattr(settings, "BOT_TOKEN", BOT_TOKEN)
    data = {**sign({"id": 42, "auth_date": int(time.time())}), "hash": "0" * 64}
    r = await api_client.post("/api/auth/telegram", json=data)
    assert r.status_code == 401 and "set-cookie" not in r.headers
    assert "không hợp lệ" in r.json()["detail"]
    assert (await api_client.get("/api/me")).status_code == 401


async def test_dev_login_disabled_is_404(api_client, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_DEV_LOGIN", False)
    assert (await api_client.post("/api/auth/dev-login", json={"chat_id": 7})).status_code == 404


async def test_dev_login_then_logout(api_client, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_DEV_LOGIN", True)
    assert (await api_client.post("/api/auth/dev-login", json={"chat_id": 7, "first_name": "Dev"})).status_code == 200
    assert (await api_client.get("/api/me")).json()["chat_id"] == 7
    assert (await api_client.post("/api/auth/logout")).status_code == 204
    assert (await api_client.get("/api/me")).status_code == 401
    assert (await api_client.post("/api/auth/logout")).status_code == 204  # idempotent


async def test_auth_config(api_client, monkeypatch):
    monkeypatch.setattr(settings, "TELEGRAM_BOT_USERNAME", "pricebot_test_bot")
    monkeypatch.setattr(settings, "AUTH_DEV_LOGIN", True)
    assert (await api_client.get("/api/auth/config")).json() == {"bot_username": "pricebot_test_bot", "dev_login": True}


async def test_login_rate_limited(api_client, monkeypatch):
    monkeypatch.setattr(settings, "AUTH_LIMIT", 2)
    monkeypatch.setattr(settings, "AUTH_DEV_LOGIN", True)
    codes = [(await api_client.post("/api/auth/dev-login", json={"chat_id": 7})).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_dev_login_refused_in_production(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_DEV_LOGIN", True)
    monkeypatch.setattr(settings, "ENV", "production")
    with pytest.raises(RuntimeError):
        create_app()


@pytest.mark.parametrize("env", ["prod", "Production", "staging"])
def test_dev_login_only_allowed_in_dev(monkeypatch, env):
    # Final review: chỉ chặn đúng chuỗi "production" là chưa đủ
    monkeypatch.setattr(settings, "AUTH_DEV_LOGIN", True)
    monkeypatch.setattr(settings, "ENV", env)
    with pytest.raises(RuntimeError):
        create_app()


async def test_missing_hash_is_401(api_client, monkeypatch):
    monkeypatch.setattr(settings, "BOT_TOKEN", BOT_TOKEN)
    r = await api_client.post("/api/auth/telegram", json={"id": 42, "auth_date": int(time.time())})
    assert r.status_code == 401 and "set-cookie" not in r.headers


async def test_expired_auth_date_is_401(api_client, monkeypatch):
    monkeypatch.setattr(settings, "BOT_TOKEN", BOT_TOKEN)
    r = await api_client.post("/api/auth/telegram", json=sign({"id": 42, "auth_date": int(time.time()) - 2 * 86400}))
    assert r.status_code == 401 and "set-cookie" not in r.headers
