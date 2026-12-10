from datetime import datetime, timezone

from app.config import settings
from app.main import admin_reset_reply
from app.products import repo
from app.shops import parse_product_url

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)


async def test_admin_reset_ignores_non_admin(db_pool, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_CHAT_ID", 1)
    assert await admin_reset_reply(db_pool, 2, "/admin_reset tiki", NOW) is None


async def test_admin_reset_ignored_when_admin_not_configured(db_pool, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_CHAT_ID", None)
    assert await admin_reset_reply(db_pool, 1, "/admin_reset tiki", NOW) is None


async def test_admin_reset_rejects_unknown_shop(db_pool, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_CHAT_ID", 1)
    assert (await admin_reset_reply(db_pool, 1, "/admin_reset shopee", NOW)).startswith("Cú pháp")
    assert (await admin_reset_reply(db_pool, 1, "/admin_reset", NOW)).startswith("Cú pháp")


async def test_admin_reset_resets_broken(db_pool, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_CHAT_ID", 1)
    row, _ = await repo.upsert_product(db_pool, parse_product_url("https://tiki.vn/p-p1.html"), NOW)
    await db_pool.execute("UPDATE products SET status = 'broken', fail_count = 5 WHERE id = $1", row["id"])
    assert await admin_reset_reply(db_pool, 1, "/admin_reset tiki", NOW) == \
        "Đã đặt lại 1 sản phẩm lỗi của tiki. Scheduler sẽ cào lại trong vòng 5 phút."


async def test_start_reenables_messages(db_pool):
    from types import SimpleNamespace

    from app.main import ensure_user

    await db_pool.execute("INSERT INTO users (chat_id, can_receive_messages) VALUES (5, FALSE)")
    msg = SimpleNamespace(from_user=SimpleNamespace(username="u"), chat=SimpleNamespace(id=5))
    await ensure_user(db_pool, msg)
    assert await db_pool.fetchval("SELECT can_receive_messages FROM users WHERE chat_id = 5") is True
