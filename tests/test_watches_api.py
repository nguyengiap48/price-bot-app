import pytest

from app.config import settings


async def login(api_client, chat_id: int, monkeypatch) -> None:
    monkeypatch.setattr(settings, "AUTH_DEV_LOGIN", True)
    api_client.cookies.clear()
    r = await api_client.post("/api/auth/dev-login", json={"chat_id": chat_id})
    assert r.status_code == 200


async def new_product(app_obj, external_id: str) -> int:
    return await app_obj.state.pool.fetchval(
        "INSERT INTO products (shop, external_id, canonical_url, status, current_price) "
        "VALUES ('tiki', $1, 'https://tiki.vn/product-p' || $1 || '.html', 'active', 31990000) RETURNING id",
        external_id,
    )


@pytest.fixture
async def product_id(app_obj):
    return await new_product(app_obj, "1")


async def test_requires_login(api_client):
    assert (await api_client.get("/api/watches")).status_code == 401


async def test_create_list_update_delete(api_client, product_id, monkeypatch):
    await login(api_client, 1, monkeypatch)
    r = await api_client.post("/api/watches", json={"product_id": product_id, "target_price": 30_000_000})
    assert r.status_code == 201 and r.json()["armed"] is True and r.json()["product"]["id"] == product_id
    wid = r.json()["id"]
    assert (await api_client.post("/api/watches", json={"product_id": product_id, "notify_any_drop": True})).status_code == 200
    assert [w["id"] for w in (await api_client.get("/api/watches")).json()] == [wid]
    assert (await api_client.patch(f"/api/watches/{wid}", json={"is_active": False})).json()["is_active"] is False
    r = await api_client.patch(f"/api/watches/{wid}", json={"target_price": None})   # còn notify_any_drop
    assert r.status_code == 200 and r.json()["target_price"] is None
    r = await api_client.patch(f"/api/watches/{wid}", json={"notify_any_drop": False})
    assert r.status_code == 422 and "mức giá" in r.json()["detail"]
    assert (await api_client.delete(f"/api/watches/{wid}")).status_code == 204
    assert (await api_client.delete(f"/api/watches/{wid}")).status_code == 404


async def test_create_schedules_crawl(api_client, app_obj, product_id, monkeypatch):
    await app_obj.state.pool.execute("UPDATE products SET next_check_at = NULL WHERE id = $1", product_id)
    await login(api_client, 1, monkeypatch)
    await api_client.post("/api/watches", json={"product_id": product_id, "target_price": 1})
    assert await app_obj.state.pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", product_id) is not None


async def test_create_needs_condition_and_existing_product(api_client, product_id, monkeypatch):
    await login(api_client, 1, monkeypatch)
    r = await api_client.post("/api/watches", json={"product_id": product_id})
    assert r.status_code == 422 and "mức giá" in r.json()["detail"]
    assert (await api_client.post("/api/watches", json={"product_id": 999999, "target_price": 1})).status_code == 404
    assert (await api_client.post("/api/watches", json={"product_id": product_id, "target_price": 0})).status_code == 422


async def test_cannot_touch_other_users_watch(api_client, product_id, monkeypatch):
    await login(api_client, 1, monkeypatch)
    wid = (await api_client.post("/api/watches", json={"product_id": product_id, "target_price": 5})).json()["id"]
    await login(api_client, 2, monkeypatch)
    assert (await api_client.patch(f"/api/watches/{wid}", json={"target_price": 1})).status_code == 404
    assert (await api_client.delete(f"/api/watches/{wid}")).status_code == 404
    assert (await api_client.get("/api/watches")).json() == []
    await login(api_client, 1, monkeypatch)
    assert (await api_client.get("/api/watches")).json()[0]["target_price"] == 5


async def test_watch_limit(api_client, app_obj, monkeypatch):
    monkeypatch.setattr(settings, "WATCH_LIMIT", 2)
    await login(api_client, 1, monkeypatch)
    ids = [await new_product(app_obj, str(i)) for i in range(3)]
    codes = [(await api_client.post("/api/watches", json={"product_id": i, "target_price": 1})).status_code for i in ids]
    assert codes == [201, 201, 409]
    # sửa watch đã có không bị chặn bởi giới hạn
    assert (await api_client.post("/api/watches", json={"product_id": ids[0], "target_price": 2})).status_code == 200
    # tạm dừng một cái thì bật lại được; đã đủ 2 cái đang bật thì bật lại bị chặn
    w0 = (await api_client.get("/api/watches")).json()
    first = next(w for w in w0 if w["product_id"] == ids[0])
    await api_client.patch(f"/api/watches/{first['id']}", json={"is_active": False})
    assert (await api_client.post("/api/watches", json={"product_id": ids[2], "target_price": 1})).status_code == 201
    assert (await api_client.patch(f"/api/watches/{first['id']}", json={"is_active": True})).status_code == 409


async def _shopee(app_obj, i: int) -> int:
    return await app_obj.state.pool.fetchval(
        "INSERT INTO products (shop, external_id, canonical_url, status, current_price) "
        "VALUES ('shopee', $1, $2, 'active', 100000) RETURNING id", f"1.{i}", f"https://shopee.vn/product/1/{i}")


async def test_shopee_watch_limit_api(api_client, app_obj, monkeypatch):
    from app.api.routes.watches import SHOPEE_LIMIT_MSG
    await login(api_client, 1, monkeypatch)
    ids = [await _shopee(app_obj, i) for i in range(6)]
    wids = [(await api_client.post("/api/watches", json={"product_id": p, "target_price": 1000})).json()["id"]
            for p in ids[:5]]
    r = await api_client.post("/api/watches", json={"product_id": ids[5], "target_price": 1000})
    assert r.status_code == 409 and r.json()["detail"] == SHOPEE_LIMIT_MSG.format(n=5)
    assert (await api_client.patch(f"/api/watches/{wids[0]}", json={"is_active": False})).status_code == 200
    assert (await api_client.post("/api/watches", json={"product_id": ids[5], "target_price": 1000})).status_code == 201
    r = await api_client.patch(f"/api/watches/{wids[0]}", json={"is_active": True})
    assert r.status_code == 409 and r.json()["detail"] == SHOPEE_LIMIT_MSG.format(n=5)
