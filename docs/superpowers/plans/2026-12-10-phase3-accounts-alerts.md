# Giai đoạn 3 (Tài khoản & cảnh báo) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Người dùng đăng nhập bằng Telegram (dev: đăng nhập thử bằng `chat_id`), đặt cảnh báo giá cho sản phẩm (ngưỡng giá và/hoặc "báo khi giảm"), quản lý ở trang "Theo dõi của tôi", và nhận tin Telegram đúng một lần mỗi khi giá chạm ngưỡng (tự bật lại khi giá lên lại), qua một `notifier` riêng có giới hạn tốc độ.

**Architecture:** `app/auth/` (kiểm chữ ký Telegram, user, session trong Postgres) + `app/api/routes/auth.py`; `app/watches/repo.py` + `app/api/routes/watches.py`; luật cảnh báo thuần ở `app/alerts/rules.py`, nội dung tin ở `app/alerts/messages.py`; `app/alerts/service.py` ghi kết quả cào và xét watch trong **cùng transaction**, `XADD notify:telegram` trước khi commit; `app.notifier` (Deployment 1 replica) đọc stream, gửi Bot API bằng httpx, xử lý 403/429. Web thêm `/login`, `/me/watches`, khung theo dõi trên `/p/:id`.

**Tech Stack:** Python 3.12, asyncpg, redis.asyncio Streams, httpx, FastAPI, Alembic; React 19 + TanStack Query + React Router; Helm/ArgoCD.

**Spec:** `docs/superpowers/specs/2026-12-09-product-price-tracker-design.md` (mục 6.1 `users`/`watches`, 6.3 tin báo broken/unavailable, 6.4, 6.5 auth/watches/session, 6.6, 6.7 trang 2–3, 6.9, 6.11; giai đoạn 3 ở 6.12).

## Global Constraints

- Không làm hỏng bot, `/track`, `/hunt`, `price_history`. Migration chỉ **thêm** bảng/cột; cột mới của `users` phải có mặc định để `INSERT INTO users (chat_id, username)` của bot cũ vẫn chạy.
- Không thêm thư viện Python hay npm mới. Gửi Telegram bằng `httpx` (không dùng aiogram trong notifier để test được bằng `MockTransport`).
- Kiểm chữ ký Telegram đúng đặc tả: `data_check_string` = các cặp `key=value` của mọi trường trừ `hash`, sắp theo key, nối bằng `\n`; `secret_key = SHA256(BOT_TOKEN)`; `hash = hex(HMAC_SHA256(secret_key, data_check_string))`; so sánh bằng `hmac.compare_digest`; `auth_date` không cũ hơn 86400 giây.
- Session: cookie `pb_session`, `HttpOnly`, `SameSite=Lax`, `Secure` theo `COOKIE_SECURE`, `Path=/`, TTL 30 ngày; giá trị là `secrets.token_urlsafe(32)`, DB chỉ lưu `sha256` hex. Không JWT.
- `AUTH_DEV_LOGIN` mặc định `false`; API **từ chối khởi động** nếu bật mà `ENV=production`.
- Giới hạn tốc độ `/api/auth/telegram` và `/api/auth/dev-login` theo IP, bộ đếm trên `redis-queue` (redis lỗi thì cho qua, như `POST /api/products`).
- Tối đa **30** watch đang bật / người dùng.
- Luật cảnh báo (6.4): ngưỡng — `armed` và `price <= target_price` → báo, `armed=false`; `price > target_price` → `armed=true`. Báo khi giảm — giảm ≥ 1% so với giá lần cào trước. Hết hàng → không báo, giữ nguyên `armed`. Không cooldown theo giờ.
- Tin báo một lần khi sản phẩm **chuyển sang** `broken`/`unavailable` cho mọi watch đang bật.
- Stream `notify:telegram`, group `notifiers`, message `{chat_id, text, kind, ref_id}`, `MAXLEN ~ 10000`. Notifier: ~25 tin/giây toàn cục, 1 tin/giây/chat; 403 → `users.can_receive_messages=false`; 429 → chờ `retry_after`.
- Lịch cào: sản phẩm có watch đang bật → 2h (đã có `has_active_watch` trong `next_check_after_success`).
- Metric `notifications_sent_total{result}`; alert "Notifier lỗi liên tục".
- Tài nguyên notifier: 1 replica, limit ≤ 256Mi.
- Chuỗi hiển thị tiếng Việt; tiền theo `formatVnd` (`95.000.000 đ`). Không đưa secret vào Git.

## Review Focus

1. Giá đứng yên dưới ngưỡng qua nhiều lần cào → **đúng một** tin; giá lên trên ngưỡng rồi xuống lại → tin thứ hai. Test: Task 4 `test_target_fires_once_then_rearms`, Task 6 `test_price_staying_below_target_notifies_once`.
2. `redis-queue` sập đúng lúc worker ghi giá có watch → transaction rollback (giá, `armed` không đổi), message không ack, lần xử lý lại vẫn báo. Test: Task 6 `test_queue_down_rolls_back_and_keeps_alert`.
3. Dữ liệu đăng nhập giả/cũ (sai hash, sửa một trường, thiếu hash, `auth_date` quá 1 ngày) → 401, không tạo session. Test: Task 2 `test_verify_rejects_*`, Task 3 `test_telegram_login_rejects_bad_hash`.
4. Người A sửa/xóa watch của người B → 404, watch của B không đổi. Test: Task 7 `test_cannot_touch_other_users_watch`.
5. Telegram trả 429 → notifier chờ `retry_after` rồi gửi lại **cùng** tin (không mất, không ack sớm); 403 → đánh dấu user, ack. Test: Task 8 `test_429_waits_and_resends`, `test_403_marks_user_and_acks`.

---

## File Structure

**price-bot-app**

| File | Trách nhiệm |
|---|---|
| `migrations/versions/0003_accounts_watches.py` | cột mới `users`; bảng `sessions`, `watches` |
| `app/config.py` (sửa) | `AUTH_DEV_LOGIN`, `TELEGRAM_BOT_USERNAME`, `COOKIE_SECURE`, `SESSION_TTL_DAYS`, `AUTH_LIMIT`, `AUTH_WINDOW_SECONDS`, `WATCH_LIMIT`, `PUBLIC_BASE_URL`, `NOTIFY_GLOBAL_PER_SECOND`, `NOTIFY_PER_CHAT_SECONDS` |
| `app/auth/telegram.py` | kiểm chữ ký Telegram Login |
| `app/auth/repo.py` | user đăng nhập, session, `set_can_receive`, dọn session hết hạn |
| `app/api/limits.py` | `within_rate_limit` dùng chung (fail-open) |
| `app/api/routes/auth.py`, `app/api/deps.py` (sửa), `app/api/schemas.py` (sửa), `app/api/main.py` (sửa) | `/api/auth/*`, `/api/me`, `get_current_user`, chặn dev login ở production |
| `app/alerts/rules.py` | `evaluate_watch` (thuần) |
| `app/alerts/messages.py` | nội dung tin Telegram |
| `app/watches/repo.py` | SQL watch |
| `app/queue/streams.py` (sửa), `app/queue/notify.py` | tham số stream/group; `Notification`, `enqueue_notification` |
| `app/products/schedule.py`, `app/products/repo.py` (sửa) | watch ảnh hưởng lịch cào khi lỗi; `record_success_locked` public |
| `app/alerts/service.py` | ghi kết quả cào + xét watch + XADD trong một transaction |
| `app/product_worker.py` (sửa) | dùng `alerts.service` |
| `app/api/routes/watches.py` | `/api/watches*` |
| `app/notifier.py` | `python -m app.notifier` |
| `app/main.py` (sửa), `app/scheduler.py` (sửa) | `/start` bật lại nhận tin; dọn session |
| `app/metrics.py` (sửa) | `NOTIFICATIONS_SENT_TOTAL` |
| `web/src/lib/{api,auth,format,status}.ts`, `web/src/components/{Layout,TelegramLoginButton,WatchPanel}.tsx`, `web/src/pages/{LoginPage,WatchesPage,ProductPage}.tsx`, `web/src/App.tsx` | giao diện |

**price-bot-gitops**: `templates/notifier.yaml`, `templates/api.yaml` (sửa), `templates/product-worker.yaml` (sửa), `templates/monitoring.yaml` (sửa), `values.yaml` (sửa), `scripts/check_chart.py` (sửa), `README.md` (sửa).

---

### Task 1: Migration 0003 và cấu hình

**Files:**
- Create: `migrations/versions/0003_accounts_watches.py`
- Modify: `app/config.py`, `tests/test_migrations.py` (test cũ kỳ vọng head `0002` → `0003`)

**Interfaces:**
- Produces: `users` thêm `first_name TEXT`, `photo_url TEXT`, `last_login_at TIMESTAMPTZ`, `can_receive_messages BOOLEAN NOT NULL DEFAULT TRUE` (dùng `ADD COLUMN IF NOT EXISTS`).
- Produces: `sessions(id TEXT PRIMARY KEY, chat_id BIGINT NOT NULL REFERENCES users(chat_id) ON DELETE CASCADE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), expires_at TIMESTAMPTZ NOT NULL)`, index `ix_sessions_expires_at (expires_at)`, `ix_sessions_chat_id (chat_id)`.
- Produces: `watches(id SERIAL PRIMARY KEY, chat_id BIGINT NOT NULL REFERENCES users(chat_id) ON DELETE CASCADE, product_id BIGINT NOT NULL REFERENCES products(id) ON DELETE CASCADE, target_price BIGINT CHECK (target_price IS NULL OR target_price > 0), notify_any_drop BOOLEAN NOT NULL DEFAULT FALSE, is_active BOOLEAN NOT NULL DEFAULT TRUE, armed BOOLEAN NOT NULL DEFAULT TRUE, last_notified_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), UNIQUE (chat_id, product_id), CONSTRAINT ck_watches_has_condition CHECK (target_price IS NOT NULL OR notify_any_drop))`, index `ix_watches_product_active ON watches (product_id) WHERE is_active`.
- Produces `settings`: `AUTH_DEV_LOGIN: bool` (env `true|1|yes`, không phân biệt hoa thường → True; mặc định False), `TELEGRAM_BOT_USERNAME: str = ""`, `COOKIE_SECURE: bool = False` (cùng cách đọc bool), `SESSION_TTL_DAYS: int = 30`, `AUTH_LIMIT: int = 20`, `AUTH_WINDOW_SECONDS: int = 300`, `WATCH_LIMIT: int = 30`, `PUBLIC_BASE_URL: str = ""` (bỏ `/` cuối), `NOTIFY_GLOBAL_PER_SECOND: float = 25`, `NOTIFY_PER_CHAT_SECONDS: float = 1.0`.

- [ ] **Step 1: Write the failing tests** (thêm vào `tests/test_migrations.py`)

```python
async def test_0003_adds_accounts_and_watches(fresh_db_url):
    upgrade_to_head(fresh_db_url)
    conn = await asyncpg.connect(fresh_db_url)
    try:
        assert await conn.fetchval("SELECT version_num FROM alembic_version") == "0003"
        cols = {r["column_name"] for r in await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'users'")}
        assert {"first_name", "photo_url", "last_login_at", "can_receive_messages"} <= cols
        # Bot cũ vẫn chèn được user bằng 2 cột
        await conn.execute("INSERT INTO users (chat_id, username) VALUES (1, 'a')")
        assert await conn.fetchval("SELECT can_receive_messages FROM users WHERE chat_id = 1") is True
        pid = await conn.fetchval("INSERT INTO products (shop, external_id, canonical_url) VALUES ('tiki','1','u') RETURNING id")
        await conn.execute("INSERT INTO watches (chat_id, product_id, target_price) VALUES (1, $1, 100)", pid)
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute("INSERT INTO watches (chat_id, product_id, notify_any_drop) VALUES (1, $1, TRUE)", pid)
        await conn.execute("INSERT INTO sessions (id, chat_id, expires_at) VALUES ('h', 1, NOW())")
    finally:
        await conn.close()

async def test_watch_needs_a_condition(fresh_db_url):
    upgrade_to_head(fresh_db_url)
    conn = await asyncpg.connect(fresh_db_url)
    try:
        await conn.execute("INSERT INTO users (chat_id) VALUES (1)")
        pid = await conn.fetchval("INSERT INTO products (shop, external_id, canonical_url) VALUES ('tiki','1','u') RETURNING id")
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("INSERT INTO watches (chat_id, product_id) VALUES (1, $1)", pid)
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("INSERT INTO watches (chat_id, product_id, target_price) VALUES (1, $1, 0)", pid)
    finally:
        await conn.close()
```

- [ ] **Step 2: Run** `pytest tests/test_migrations.py -v` — Expected: 2 test mới FAIL (version `0002` / bảng không tồn tại).
- [ ] **Step 3: Implement** `0003_accounts_watches.py` (`revision="0003"`, `down_revision="0002"`, SQL thuần như Interfaces; `downgrade` xóa `watches`, `sessions` và 4 cột mới) và các thuộc tính `settings`.
- [ ] **Step 4: Run** `pytest tests/test_migrations.py -v` — Expected: PASS toàn bộ (sửa test cũ đang kỳ vọng head `0002` thành `0003`).
- [ ] **Step 5: Commit** `git commit -m "feat: add sessions and watches tables, user login columns"`

---

### Task 2: Kiểm chữ ký Telegram và kho user/session

**Files:**
- Create: `app/auth/__init__.py`, `app/auth/telegram.py`, `app/auth/repo.py`
- Modify: `app/scheduler.py` (dọn session hết hạn)
- Test: `tests/test_auth.py`

**Interfaces:**
- Produces (`app/auth/telegram.py`): `class InvalidLogin(Exception)`; `@dataclass(frozen=True) TelegramUser(id: int, first_name: str | None, username: str | None, photo_url: str | None)`; `MAX_AUTH_AGE_SECONDS = 86400`; `def verify_telegram_login(data: Mapping[str, object], bot_token: str, now: float, max_age: int = MAX_AUTH_AGE_SECONDS) -> TelegramUser` — giá trị được `str()` khi ghép chuỗi; bỏ các trường `None`; thiếu `hash`/`id`/`auth_date`, sai hash, `now - auth_date > max_age` hoặc `auth_date > now + 300` → `InvalidLogin`; `bot_token` rỗng → `InvalidLogin`.
- Produces (`app/auth/repo.py`), mọi hàm nhận `Executor` (Connection | Pool):
  - `SESSION_TTL = timedelta(days=settings.SESSION_TTL_DAYS)`; `def hash_token(token: str) -> str` (sha256 hex)
  - `async def upsert_login_user(conn, user: TelegramUser, now: datetime) -> None` — chèn/cập nhật `username`, `first_name`, `photo_url`, `last_login_at=now`, `can_receive_messages=TRUE`
  - `async def create_session(conn, chat_id: int, now: datetime, ttl: timedelta = SESSION_TTL) -> str` — trả token gốc
  - `async def get_session_user(conn, token: str, now: datetime) -> asyncpg.Record | None` — dòng `users` nếu session còn hạn
  - `async def delete_session(conn, token: str) -> None`
  - `async def purge_expired_sessions(conn, now: datetime) -> int`
  - `async def set_can_receive(conn, chat_id: int, value: bool) -> None`

- [ ] **Step 1: Write the failing tests**

```python
BOT_TOKEN = "123:ABC"

def sign(data: dict, token: str = BOT_TOKEN) -> dict:
    check = "\n".join(f"{k}={data[k]}" for k in sorted(data))
    secret = hashlib.sha256(token.encode()).digest()
    return {**data, "hash": hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()}

NOW = 1_800_000_000.0
VALID = {"id": 42, "first_name": "An", "username": "an_vn", "photo_url": "https://t.me/i/a.jpg", "auth_date": int(NOW) - 60}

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

def test_verify_rejects_other_bot_token():
    with pytest.raises(InvalidLogin):
        verify_telegram_login(sign(VALID, "999:XYZ"), BOT_TOKEN, NOW)

async def test_session_roundtrip_and_expiry(db_pool):
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    await upsert_login_user(db_pool, TelegramUser(42, "An", "an_vn", None), now)
    token = await create_session(db_pool, 42, now)
    assert (await get_session_user(db_pool, token, now))["first_name"] == "An"
    assert await db_pool.fetchval("SELECT count(*) FROM sessions WHERE id = $1", token) == 0  # chỉ lưu hash
    assert await get_session_user(db_pool, token, now + timedelta(days=31)) is None
    assert await purge_expired_sessions(db_pool, now + timedelta(days=31)) == 1

async def test_login_reenables_messages(db_pool):
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    await upsert_login_user(db_pool, TelegramUser(42, "An", None, None), now)
    await set_can_receive(db_pool, 42, False)
    await upsert_login_user(db_pool, TelegramUser(42, "An", None, None), now)
    assert await db_pool.fetchval("SELECT can_receive_messages FROM users WHERE chat_id = 42") is True
```

- [ ] **Step 2: Run** `pytest tests/test_auth.py -v` — Expected: FAIL (`ModuleNotFoundError: app.auth`).
- [ ] **Step 3: Implement** `app/auth/telegram.py`, `app/auth/repo.py` theo Interfaces; trong `app/scheduler.py` `main()`, sau khi chạy scheduler gọi `purge_expired_sessions(pool, now)` trong `try/except Exception` (chỉ log, không làm hỏng lần chạy).
- [ ] **Step 4: Run** `pytest tests/test_auth.py tests/test_scheduler.py -v` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: verify Telegram login and store hashed sessions"`

---

### Task 3: API đăng nhập

**Files:**
- Create: `app/api/limits.py`, `app/api/routes/auth.py`
- Modify: `app/api/products.py` (`within_add_limit` gọi `within_rate_limit`), `app/api/deps.py`, `app/api/schemas.py`, `app/api/main.py`, `openapi.json`
- Test: `tests/test_auth_api.py`

**Interfaces:**
- Consumes: Task 2.
- Produces (`app/api/limits.py`): `async def within_rate_limit(queue, key: str, limit: int, window_seconds: int) -> bool` (redis lỗi → log + `True`).
- Produces (`app/api/deps.py`): `SESSION_COOKIE = "pb_session"`; `async def get_optional_user(request, pool=Depends(get_pool)) -> asyncpg.Record | None`; `async def get_current_user(user=Depends(get_optional_user)) -> asyncpg.Record` (None → 401 `"Bạn cần đăng nhập."`).
- Produces (`app/api/schemas.py`): `MeOut(chat_id: int, username: str | None, first_name: str | None, photo_url: str | None)`; `AuthConfig(bot_username: str | None, dev_login: bool)`; `TelegramLoginRequest` (`model_config = ConfigDict(extra="allow")`; `id: int`, `auth_date: int`, `hash: str`, `first_name/last_name/username/photo_url: str | None = None`); `DevLoginRequest(chat_id: int = Field(gt=0), first_name: str | None = Field(None, max_length=64))`.
- Produces (`app/api/main.py`): `def check_auth_settings(s) -> None` — `s.AUTH_DEV_LOGIN and s.ENV == "production"` → `RuntimeError("AUTH_DEV_LOGIN không được bật khi ENV=production")`; `create_app` gọi nó trước khi tạo app.
- Routes:
  - `GET /api/auth/config` → `AuthConfig` (`bot_username` = `settings.TELEGRAM_BOT_USERNAME or None`).
  - `POST /api/auth/telegram` → 200 `MeOut` + cookie; 401 `"Dữ liệu đăng nhập Telegram không hợp lệ hoặc đã hết hạn."`; 429 `"Bạn đăng nhập quá nhiều lần, vui lòng thử lại sau ít phút."` (key `ratelimit:auth:{ip}`, `AUTH_LIMIT`/`AUTH_WINDOW_SECONDS`). Kiểm bằng `body.model_dump(exclude_none=True)` (giữ trường lạ).
  - `POST /api/auth/dev-login` → như trên khi `settings.AUTH_DEV_LOGIN`; tắt → 404. Upsert user `TelegramUser(chat_id, first_name, None, None)`.
  - `POST /api/auth/logout` → 204, xóa session (nếu có) và xóa cookie; không cần session hợp lệ (idempotent).
  - `GET /api/me` → `MeOut` | 401.
- Cookie: `response.set_cookie(SESSION_COOKIE, token, max_age=SESSION_TTL_DAYS*86400, httponly=True, samesite="lax", secure=settings.COOKIE_SECURE, path="/")`.

- [ ] **Step 1: Write the failing tests** (`sign`, `BOT_TOKEN` như Task 2; `monkeypatch.setattr(settings, "BOT_TOKEN", BOT_TOKEN)`)

```python
async def test_telegram_login_sets_cookie_and_me_works(api_client, monkeypatch):
    monkeypatch.setattr(settings, "BOT_TOKEN", BOT_TOKEN)
    r = await api_client.post("/api/auth/telegram", json=sign({"id": 42, "first_name": "An", "auth_date": int(time.time())}))
    assert r.status_code == 200 and r.json()["chat_id"] == 42
    cookie = r.headers["set-cookie"].lower()
    assert "pb_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert (await api_client.get("/api/me")).json()["first_name"] == "An"

async def test_telegram_login_rejects_bad_hash(api_client, monkeypatch):
    monkeypatch.setattr(settings, "BOT_TOKEN", BOT_TOKEN)
    data = {**sign({"id": 42, "auth_date": int(time.time())}), "hash": "0" * 64}
    r = await api_client.post("/api/auth/telegram", json=data)
    assert r.status_code == 401 and "set-cookie" not in r.headers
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
```

- [ ] **Step 2: Run** `pytest tests/test_auth_api.py -v` — Expected: FAIL (404 cho `/api/auth/*`).
- [ ] **Step 3: Implement** theo Interfaces; `include_router(auth.router)`.
- [ ] **Step 4: Run** `pytest tests/test_auth_api.py tests/test_products_api.py -v` — Expected: PASS.
- [ ] **Step 5: Regenerate** `python scripts/export_openapi.py` — Expected: `openapi.json` có `/api/auth/telegram`, `/api/auth/dev-login`, `/api/auth/logout`, `/api/auth/config`, `/api/me`.
- [ ] **Step 6: Commit** `git commit -m "feat: add Telegram login, dev login and session cookie API"`

---

### Task 4: Luật cảnh báo và nội dung tin

**Files:**
- Create: `app/alerts/__init__.py`, `app/alerts/rules.py`, `app/alerts/messages.py`
- Test: `tests/test_alert_rules.py`

**Interfaces:**
- Produces (`rules.py`): `DROP_MIN_PERCENT = 1`; `@dataclass(frozen=True) WatchDecision(notify: Literal["target", "drop"] | None, armed: bool)`; `def evaluate_watch(*, target_price: int | None, notify_any_drop: bool, armed: bool, prev_price: int | None, price: int, in_stock: bool) -> WatchDecision`. Thứ tự: hết hàng → `(None, armed)`; ngưỡng (nếu có) quyết định `armed` mới và có thể `"target"`; nếu chưa báo `"target"` mà `notify_any_drop` và `prev_price` có và `price * 100 <= prev_price * (100 - DROP_MIN_PERCENT)` → `"drop"`.
- Produces (`messages.py`): `SHOP_NAMES = {"tiki": "Tiki", "cellphones": "CellphoneS", "fptshop": "FPT Shop", "tgdd": "Thế Giới Di Động"}`; `def fmt_vnd(n: int) -> str` (`95.000.000 đ`); `def price_alert_text(kind, *, product_id, title, shop, url, price, prev_price, target_price, base_url) -> str`; `def status_notice_text(status, *, product_id, title, shop, base_url) -> str`. Tên sản phẩm và URL qua `html.escape`; tên rỗng → `Sản phẩm #<id>`. Dòng cuối `Lịch sử giá: {base_url}/p/{id}` chỉ khi `base_url` khác rỗng. Nội dung (HTML Telegram):
  - target: `🔔 Giá đã chạm ngưỡng!\n<b>{title}</b>\nGiá hiện tại: <b>{price}</b> (ngưỡng của bạn: {target})\n{shop_name}: {url}`
  - drop: `📉 Giá giảm {pct}%\n<b>{title}</b>\n{prev} → <b>{price}</b>\n{shop_name}: {url}` với `pct = max(1, round((prev - price) * 100 / prev))`
  - broken: `⚠️ Tạm thời không cập nhật được giá\n<b>{title}</b> ({shop_name})\nCó thể sàn vừa đổi giao diện. Hệ thống tự thử lại mỗi ngày.`
  - unavailable: `⚠️ Sản phẩm không còn bán\n<b>{title}</b> ({shop_name})\nHệ thống sẽ kiểm tra lại mỗi ngày.`

- [ ] **Step 1: Write the failing tests**

```python
def ev(**kw):
    base = dict(target_price=None, notify_any_drop=False, armed=True, prev_price=None, price=100, in_stock=True)
    return evaluate_watch(**{**base, **kw})

def test_target_fires_once_then_rearms():
    d1 = ev(target_price=100, armed=True, price=100)
    assert d1 == WatchDecision("target", False)
    assert ev(target_price=100, armed=False, price=90) == WatchDecision(None, False)    # đứng dưới ngưỡng: im
    assert ev(target_price=100, armed=False, price=101) == WatchDecision(None, True)    # lên lại: bật lại
    assert ev(target_price=100, armed=True, price=95) == WatchDecision("target", False)

def test_out_of_stock_never_notifies_or_changes_armed():
    assert ev(target_price=100, armed=True, price=50, in_stock=False) == WatchDecision(None, True)
    assert ev(target_price=100, armed=False, price=500, in_stock=False) == WatchDecision(None, False)

def test_drop_needs_one_percent():
    assert ev(notify_any_drop=True, prev_price=10_000, price=9_900).notify == "drop"
    assert ev(notify_any_drop=True, prev_price=10_000, price=9_901).notify is None
    assert ev(notify_any_drop=True, prev_price=None, price=1).notify is None

def test_target_wins_over_drop():
    assert ev(target_price=100, notify_any_drop=True, prev_price=200, price=100).notify == "target"

def test_texts_escape_and_link():
    t = price_alert_text("target", product_id=5, title="<iPhone>", shop="tgdd", url="https://x/a?b=1&c=2",
                         price=31990000, prev_price=None, target_price=32000000, base_url="http://pricebot.local:30080")
    assert "&lt;iPhone&gt;" in t and "31.990.000 đ" in t and "32.000.000 đ" in t
    assert "Thế Giới Di Động: https://x/a?b=1&amp;c=2" in t and t.endswith("Lịch sử giá: http://pricebot.local:30080/p/5")
    s = status_notice_text("unavailable", product_id=5, title=None, shop="tiki", base_url="")
    assert "Sản phẩm #5" in s and "Lịch sử giá" not in s
    d = price_alert_text("drop", product_id=5, title="A", shop="tiki", url="u", price=9_000, prev_price=10_000,
                         target_price=None, base_url="")
    assert "Giá giảm 10%" in d and "10.000 đ → <b>9.000 đ</b>" in d
```

- [ ] **Step 2: Run** `pytest tests/test_alert_rules.py -v` — Expected: FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** theo Interfaces.
- [ ] **Step 4: Run** `pytest tests/test_alert_rules.py -v` — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: add price alert rules and Telegram message texts"`

---

### Task 5: Kho watch và stream thông báo

**Files:**
- Create: `app/watches/__init__.py`, `app/watches/repo.py`, `app/queue/notify.py`
- Modify: `app/queue/streams.py`
- Test: `tests/test_watches_repo.py`, `tests/test_queue_streams.py` (thêm)

**Interfaces:**
- Produces (`streams.py`): `ensure_group(r, stream=STREAM_CRAWL, group=GROUP, start_id="$")`, `read_batch(r, consumer, count=1, block_ms=5000, stream=STREAM_CRAWL, group=GROUP)`, `claim_stale(r, consumer, min_idle_ms, count=10, stream=STREAM_CRAWL, group=GROUP)`, `ack(r, message_id, stream=STREAM_CRAWL, group=GROUP)` — tham số thêm là keyword, mặc định giữ hành vi cũ.
- Produces (`notify.py`): `STREAM_NOTIFY = "notify:telegram"`, `NOTIFY_GROUP = "notifiers"`; `@dataclass(frozen=True) Notification(chat_id: int, text: str, kind: str, ref_id: int)`; `async def enqueue_notification(r, n: Notification) -> str` (`MAXLEN ~ 10000`); `def parse_notification(fields: dict[str, str]) -> Notification | None` (thiếu/sai kiểu → None); `async def ensure_notify_group(r)` = `ensure_group(r, STREAM_NOTIFY, NOTIFY_GROUP, start_id="0")` — `"0"` để tin đẩy trước khi notifier tạo group vẫn được gửi.
- Produces (`watches/repo.py`), nhận `Executor`:
  - `async def has_active_watch(conn, product_id: int) -> bool`
  - `async def count_active(conn, chat_id: int, exclude_product_id: int | None = None) -> int`
  - `async def upsert_watch(conn, chat_id, product_id, target_price: int | None, notify_any_drop: bool) -> tuple[asyncpg.Record, bool]` — `ON CONFLICT (chat_id, product_id)` cập nhật điều kiện, `is_active=TRUE`, `armed=TRUE`; trả `(row, created)`
  - `async def start_watching(conn, product_id: int, now: datetime) -> None` — `next_check_at = LEAST(COALESCE(next_check_at, now), now + WATCHED_INTERVAL)`
  - `async def get_watch(conn, watch_id: int, chat_id: int) -> asyncpg.Record | None`
  - `async def list_watches(conn, chat_id: int) -> list[tuple[asyncpg.Record, asyncpg.Record]]` — `(watch, product)`, mới nhất trước
  - `async def update_watch(conn, watch_id, chat_id, changes: dict[str, object]) -> asyncpg.Record | None` — khóa `target_price`, `notify_any_drop`, `is_active`; đổi `target_price` hoặc bật lại `is_active` → `armed=TRUE`; vi phạm `ck_watches_has_condition` để nổi `asyncpg.CheckViolationError`
  - `async def delete_watch(conn, watch_id, chat_id) -> bool`
  - `async def active_watchers(conn, product_id: int) -> list[asyncpg.Record]` — watch đang bật của sản phẩm, JOIN `users` với `can_receive_messages`, cột `id, chat_id, target_price, notify_any_drop, armed`

- [ ] **Step 1: Write the failing tests** (fixture `user_and_product(db_pool)` chèn user 1, 2 và một product, trả `pid`)

```python
async def test_upsert_rearms_and_reactivates(db_pool, user_and_product):
    pid = user_and_product
    w, created = await upsert_watch(db_pool, 1, pid, 100, False)
    assert created and w["armed"]
    await db_pool.execute("UPDATE watches SET armed = FALSE, is_active = FALSE WHERE id = $1", w["id"])
    w2, created2 = await upsert_watch(db_pool, 1, pid, 90, True)
    assert not created2 and w2["id"] == w["id"] and w2["armed"] and w2["is_active"] and w2["target_price"] == 90

async def test_update_target_rearms_and_other_user_gets_none(db_pool, user_and_product):
    w, _ = await upsert_watch(db_pool, 1, user_and_product, 100, False)
    await db_pool.execute("UPDATE watches SET armed = FALSE WHERE id = $1", w["id"])
    assert (await update_watch(db_pool, w["id"], 1, {"target_price": 80}))["armed"] is True
    assert await update_watch(db_pool, w["id"], 2, {"is_active": False}) is None
    assert await delete_watch(db_pool, w["id"], 2) is False

async def test_active_watchers_skip_paused_and_unreachable(db_pool, user_and_product):
    pid = user_and_product
    await upsert_watch(db_pool, 1, pid, 100, False)
    w2, _ = await upsert_watch(db_pool, 2, pid, None, True)
    assert {r["chat_id"] for r in await active_watchers(db_pool, pid)} == {1, 2}
    await db_pool.execute("UPDATE users SET can_receive_messages = FALSE WHERE chat_id = 1")
    await update_watch(db_pool, w2["id"], 2, {"is_active": False})
    assert await active_watchers(db_pool, pid) == []
    assert await has_active_watch(db_pool, pid) is True   # user 1 vẫn theo dõi (lịch cào 2h)

async def test_start_watching_pulls_next_check_forward(db_pool, user_and_product):
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    await db_pool.execute("UPDATE products SET next_check_at = NULL WHERE id = $1", user_and_product)
    await start_watching(db_pool, user_and_product, now)
    assert await db_pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", user_and_product) == now

# tests/test_queue_streams.py
async def test_notify_group_receives_messages_sent_before_it_existed(queue):
    await enqueue_notification(queue, Notification(1, "hi", "target", 9))
    await ensure_notify_group(queue)
    [(mid, fields)] = await read_batch(queue, "n1", stream=STREAM_NOTIFY, group=NOTIFY_GROUP, block_ms=100)
    assert parse_notification(fields) == Notification(1, "hi", "target", 9)
    assert parse_notification({"chat_id": "x"}) is None
```

- [ ] **Step 2: Run** `pytest tests/test_watches_repo.py tests/test_queue_streams.py -v` — Expected: FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement** theo Interfaces.
- [ ] **Step 4: Run** `pytest tests/test_watches_repo.py tests/test_queue_streams.py tests/test_product_worker.py -v` — Expected: PASS (worker cũ không đổi hành vi).
- [ ] **Step 5: Commit** `git commit -m "feat: add watches repository and notify:telegram stream"`

---

### Task 6: Worker xét cảnh báo khi ghi giá

**Files:**
- Create: `app/alerts/service.py`
- Modify: `app/products/schedule.py`, `app/products/repo.py`, `app/product_worker.py`
- Test: `tests/test_alert_service.py`, `tests/test_product_schedule.py` (thêm)

**Interfaces:**
- Consumes: Task 4, Task 5.
- Produces (`schedule.py`): `next_check_after_failure(now, fail_count, status, last_viewed_at, has_active_watch: bool = False)` — broken/unavailable mà có watch đang bật → `now + RETRY_BROKEN` (không dừng).
- Produces (`repo.py`): đổi tên `_record_success_locked` → `record_success_locked` (public, giữ chữ ký); `record_failure(conn, product_id, result, now, has_active_watch: bool = False)`.
- Produces (`service.py`):
  - `async def record_crawl_success(pool, queue, product_id: int, snap: ProductSnapshot, now: datetime, rng=random.random) -> list[Notification]` — trong một transaction: `SELECT current_price, last_viewed_at FROM products WHERE id=$1 FOR UPDATE` (prev_price); tính `next_check_after_success(now, last_viewed_at, has_active_watch, rng)`; `record_success_locked`; với mỗi `active_watchers` gọi `evaluate_watch(prev_price=current_price cũ, price=snap.price, in_stock=snap.in_stock)`, cập nhật `armed` (và `last_notified_at=now` khi báo), tạo `Notification(chat_id, price_alert_text(...), kind, watch_id)` dùng `settings.PUBLIC_BASE_URL`; **`enqueue_notification` cho từng tin trước khi commit** (redis lỗi → exception → rollback). Sản phẩm không tồn tại → `[]`.
  - `async def record_crawl_failure(pool, queue, product_id: int, result: str, now: datetime) -> str` — transaction, khóa dòng, đọc status cũ; `record_failure(..., has_active_watch=...)`; nếu status mới ∈ {broken, unavailable} và khác status cũ → một `status_notice_text` cho mỗi watcher (kind = status), XADD trước commit. Trả status mới.
- `process_product` gọi hai hàm này thay cho `repo.record_success` / `repo.record_failure` (kể cả nhánh lỗi bất ngờ trong `handle_message`).

- [ ] **Step 1: Write the failing tests** (fixture: user 1, 2; product `pid` đã `active`, `current_price=100`, `last_viewed_at=now`; `snap(price)` tạo `ProductSnapshot("A", price, None, True, None)`)

```python
async def test_price_staying_below_target_notifies_once(db_pool, queue, pid):
    await upsert_watch(db_pool, 1, pid, 90, False)
    assert [n.kind for n in await record_crawl_success(db_pool, queue, pid, snap(85), NOW)] == ["target"]
    assert await record_crawl_success(db_pool, queue, pid, snap(85), NOW + H) == []
    assert await record_crawl_success(db_pool, queue, pid, snap(80), NOW + 2 * H) == []
    assert await record_crawl_success(db_pool, queue, pid, snap(95), NOW + 3 * H) == []   # bật lại
    assert [n.kind for n in await record_crawl_success(db_pool, queue, pid, snap(89), NOW + 4 * H)] == ["target"]
    assert await queue.xlen("notify:telegram") == 2

async def test_drop_watch_compares_with_previous_price(db_pool, queue, pid):
    await upsert_watch(db_pool, 2, pid, None, True)
    [n] = await record_crawl_success(db_pool, queue, pid, snap(98), NOW)
    assert n.chat_id == 2 and n.kind == "drop" and "Giá giảm 2%" in n.text

async def test_watched_product_rechecked_in_two_hours(db_pool, queue, pid):
    await upsert_watch(db_pool, 1, pid, 50, False)
    await record_crawl_success(db_pool, queue, pid, snap(100), NOW, rng=lambda: 0.5)
    assert await db_pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", pid) == NOW + timedelta(hours=2)

async def test_queue_down_rolls_back_and_keeps_alert(db_pool, queue, pid):
    await upsert_watch(db_pool, 1, pid, 90, False)
    dead = create_queue_client("redis://127.0.0.1:1/0")
    with pytest.raises(aioredis.ConnectionError):
        await record_crawl_success(db_pool, dead, pid, snap(85), NOW)
    assert await db_pool.fetchval("SELECT current_price FROM products WHERE id = $1", pid) == 100
    assert await db_pool.fetchval("SELECT armed FROM watches WHERE product_id = $1", pid) is True
    assert [n.kind for n in await record_crawl_success(db_pool, queue, pid, snap(85), NOW)] == ["target"]

async def test_broken_transition_notifies_once(db_pool, queue, pid):
    await upsert_watch(db_pool, 1, pid, 90, False)
    statuses = [await record_crawl_failure(db_pool, queue, pid, "parse_error", NOW + i * H) for i in range(6)]
    assert statuses[3] == "active" and statuses[4] == "broken" and statuses[5] == "broken"
    kinds = [f["kind"] for _, f in await queue.xrange("notify:telegram")]
    assert kinds == ["broken"]
    # có watch: broken vẫn thử lại sau 24h dù không ai xem trong 7 ngày
    await db_pool.execute("UPDATE products SET last_viewed_at = $2 WHERE id = $1", pid, NOW - timedelta(days=30))
    await record_crawl_failure(db_pool, queue, pid, "parse_error", NOW + 7 * H)
    assert await db_pool.fetchval("SELECT next_check_at FROM products WHERE id = $1", pid) == NOW + 7 * H + timedelta(hours=24)

# tests/test_product_schedule.py
def test_broken_but_watched_keeps_retrying():
    assert next_check_after_failure(NOW, 5, "broken", None, has_active_watch=True) == NOW + timedelta(hours=24)
```

- [ ] **Step 2: Run** `pytest tests/test_alert_service.py tests/test_product_schedule.py -v` — Expected: FAIL (`ModuleNotFoundError: app.alerts.service`; `unexpected keyword has_active_watch`).
- [ ] **Step 3: Implement** theo Interfaces; cập nhật `process_product`/`handle_message`.
- [ ] **Step 4: Run** `pytest -v` — Expected: PASS toàn bộ (gồm `test_product_worker.py`, `test_product_repo.py` sau khi đổi tên hàm).
- [ ] **Step 5: Commit** `git commit -m "feat: evaluate watches when recording crawl results and enqueue alerts atomically"`

---

### Task 7: API watch

**Files:**
- Create: `app/api/routes/watches.py`
- Modify: `app/api/schemas.py`, `app/api/main.py`, `openapi.json`
- Test: `tests/test_watches_api.py`

**Interfaces:**
- Consumes: Task 3 (`get_current_user`), Task 5.
- Produces (schemas): `WatchCreate(product_id: int, target_price: int | None = Field(None, gt=0, le=10**12), notify_any_drop: bool = False)`; `WatchUpdate(target_price: int | None = Field(None, gt=0, le=10**12), notify_any_drop: bool | None = None, is_active: bool | None = None)` — chỉ áp dụng trường có trong `model_fields_set` (gửi `target_price: null` = bỏ ngưỡng); `WatchOut(id, product_id, target_price, notify_any_drop, is_active, armed, last_notified_at, created_at, product: ProductOut)`.
- Routes (đều cần đăng nhập):
  - `GET /api/watches` → `list[WatchOut]`.
  - `POST /api/watches` → 201 mới / 200 đã có; 404 `"Không tìm thấy sản phẩm"`; 422 `"Hãy đặt mức giá mong muốn hoặc chọn báo khi giá giảm."` khi không có điều kiện; 409 `"Bạn chỉ được theo dõi tối đa 30 sản phẩm cùng lúc."` khi `count_active(chat_id, exclude_product_id=product_id) >= settings.WATCH_LIMIT`. Sau khi lưu gọi `start_watching`.
  - `PATCH /api/watches/{id}` → `WatchOut`; 404 `"Không tìm thấy theo dõi"` nếu không phải của mình; bật lại khi đã đủ 30 → 409; kết quả không còn điều kiện (`CheckViolationError`) → 422 cùng thông báo trên.
  - `DELETE /api/watches/{id}` → 204 | 404.

- [ ] **Step 1: Write the failing tests** (fixture `login(api_client, chat_id)` bật `AUTH_DEV_LOGIN` rồi gọi `/api/auth/dev-login`; `product_id` tạo qua `INSERT` trực tiếp vào `app_obj.state.pool`)

```python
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
    assert (await api_client.patch(f"/api/watches/{wid}", json={"target_price": None})).status_code == 200  # còn notify_any_drop
    r = await api_client.patch(f"/api/watches/{wid}", json={"notify_any_drop": False})
    assert r.status_code == 422 and "mức giá" in r.json()["detail"]
    assert (await api_client.delete(f"/api/watches/{wid}")).status_code == 204

async def test_create_needs_condition_and_existing_product(api_client, product_id, monkeypatch):
    await login(api_client, 1, monkeypatch)
    assert (await api_client.post("/api/watches", json={"product_id": product_id})).status_code == 422
    assert (await api_client.post("/api/watches", json={"product_id": 999999, "target_price": 1})).status_code == 404

async def test_cannot_touch_other_users_watch(api_client, product_id, monkeypatch):
    await login(api_client, 1, monkeypatch)
    wid = (await api_client.post("/api/watches", json={"product_id": product_id, "target_price": 5})).json()["id"]
    await login(api_client, 2, monkeypatch)
    assert (await api_client.patch(f"/api/watches/{wid}", json={"target_price": 1})).status_code == 404
    assert (await api_client.delete(f"/api/watches/{wid}")).status_code == 404
    assert (await api_client.get("/api/watches")).json() == []

async def test_watch_limit(api_client, app_obj, monkeypatch):
    monkeypatch.setattr(settings, "WATCH_LIMIT", 2)
    await login(api_client, 1, monkeypatch)
    ids = [await new_product(app_obj, str(i)) for i in range(3)]
    codes = [(await api_client.post("/api/watches", json={"product_id": i, "target_price": 1})).status_code for i in ids]
    assert codes == [201, 201, 409]
```

- [ ] **Step 2: Run** `pytest tests/test_watches_api.py -v` — Expected: FAIL (404).
- [ ] **Step 3: Implement** theo Interfaces; `include_router(watches.router)`.
- [ ] **Step 4: Run** `pytest tests/test_watches_api.py tests/test_auth_api.py -v` — Expected: PASS.
- [ ] **Step 5: Regenerate** `python scripts/export_openapi.py` — Expected: có `/api/watches`, `/api/watches/{watch_id}`.
- [ ] **Step 6: Commit** `git commit -m "feat: add watches API with per-user limit"`

---

### Task 8: Notifier

**Files:**
- Create: `app/notifier.py`
- Modify: `app/metrics.py`, `app/main.py` (`ensure_user` đặt `can_receive_messages = TRUE` khi `/start`)
- Test: `tests/test_notifier.py`, `tests/test_admin_reset.py` (thêm test `ensure_user`)

**Interfaces:**
- Consumes: Task 2 (`set_can_receive`), Task 5 (`notify.py`, `streams.py`).
- Produces (`metrics.py`): `NOTIFICATIONS_SENT_TOTAL = Counter("notifications_sent_total", ..., ["result"])`, result ∈ `ok|blocked|error|rate_limited|transient|invalid`.
- Produces (`notifier.py`):
  - `class SendThrottle(global_per_second: float, per_chat_seconds: float, clock: Callable[[], float] = time.monotonic)` với `def delay_for(chat_id: int) -> float` và `def mark_sent(chat_id: int) -> None` — khoảng cách tối thiểu `1/global_per_second` giữa hai lần gửi bất kỳ và `per_chat_seconds` giữa hai lần gửi cùng chat.
  - `@dataclass(frozen=True) SendResult(outcome: Literal["ok","blocked","error","rate_limited","transient"], retry_after: float | None = None)`
  - `class TelegramSender(client: httpx.AsyncClient, token: str)` với `async def send(n: Notification) -> SendResult` — `POST https://api.telegram.org/bot{token}/sendMessage` JSON `{chat_id, text, parse_mode: "HTML", disable_web_page_preview: true}`. 200 → ok; 403, hoặc 400 có `description` chứa `chat not found` → blocked; 429 → rate_limited với `parameters.retry_after` (thiếu → 5); 4xx khác → error; 5xx/`httpx.TransportError` → transient.
  - `@dataclass NotifierContext(pool, queue, sender, throttle, sleep=asyncio.sleep)`
  - `async def handle_notification(ctx, message_id: str, fields: dict[str, str]) -> str` — sai định dạng → ack, `invalid`; vòng: chờ `throttle.delay_for`, gửi, `mark_sent`, tăng metric; ok/error → ack; blocked → `set_can_receive(False)` + ack; rate_limited → `sleep(retry_after)` rồi gửi lại cùng tin (tối đa 5 lần, quá thì trả `rate_limited` **không ack**); transient → `raise NotifierTransientError` (không ack). Trả outcome cuối.
  - `run_loop`: `ensure_notify_group`; `claim_stale(..., 60_000, stream=STREAM_NOTIFY, group=NOTIFY_GROUP)` rồi `read_batch(...)`; transient/redis/DB lỗi → log, ngủ 5s.
  - `main()`: `settings.validate()`, metrics cổng 8000, `httpx.AsyncClient(timeout=15)`, consumer = `HOSTNAME`, dừng bằng SIGTERM như worker.

- [ ] **Step 1: Write the failing tests** (`ctx` dựng với `httpx.MockTransport`, `sleep` ghi lại thời gian chờ, throttle với clock giả)

```python
def test_throttle_per_chat_and_global():
    t = [0.0]
    th = SendThrottle(global_per_second=25, per_chat_seconds=1.0, clock=lambda: t[0])
    assert th.delay_for(1) == 0
    th.mark_sent(1)
    assert th.delay_for(1) == pytest.approx(1.0)
    assert th.delay_for(2) == pytest.approx(0.04)

async def test_ok_acks(ctx, queue):
    mid = await push(queue, Notification(1, "hi", "target", 3))
    assert await handle_notification(ctx, mid, fields_of(1, "hi")) == "ok"
    assert ctx.sent[0]["chat_id"] == 1 and ctx.sent[0]["parse_mode"] == "HTML"
    assert await pending_count(queue) == 0

async def test_429_waits_and_resends(ctx_with_responses, queue):
    ctx = ctx_with_responses([(429, {"ok": False, "parameters": {"retry_after": 7}}), (200, {"ok": True})])
    mid = await push(queue, Notification(1, "hi", "target", 3))
    assert await handle_notification(ctx, mid, fields_of(1, "hi")) == "ok"
    assert 7 in ctx.slept and len(ctx.sent) == 2 and ctx.sent[0] == ctx.sent[1]

async def test_403_marks_user_and_acks(ctx_with_responses, queue, db_pool):
    await db_pool.execute("INSERT INTO users (chat_id) VALUES (1)")
    ctx = ctx_with_responses([(403, {"ok": False, "description": "Forbidden: bot was blocked by the user"})])
    mid = await push(queue, Notification(1, "hi", "target", 3))
    assert await handle_notification(ctx, mid, fields_of(1, "hi")) == "blocked"
    assert await db_pool.fetchval("SELECT can_receive_messages FROM users WHERE chat_id = 1") is False
    assert await pending_count(queue) == 0

async def test_server_error_is_not_acked(ctx_with_responses, queue):
    ctx = ctx_with_responses([(502, {})])
    mid = await push(queue, Notification(1, "hi", "target", 3))
    with pytest.raises(NotifierTransientError):
        await handle_notification(ctx, mid, fields_of(1, "hi"))
    assert await pending_count(queue) == 1

async def test_invalid_message_is_dropped(ctx, queue):
    mid = await push_raw(queue, {"chat_id": "abc"})
    assert await handle_notification(ctx, mid, {"chat_id": "abc"}) == "invalid"

# tests/test_admin_reset.py
async def test_start_reenables_messages(db_pool):
    await db_pool.execute("INSERT INTO users (chat_id, can_receive_messages) VALUES (5, FALSE)")
    await ensure_user(db_pool, fake_message(chat_id=5, username="u"))
    assert await db_pool.fetchval("SELECT can_receive_messages FROM users WHERE chat_id = 5") is True
```

- [ ] **Step 2: Run** `pytest tests/test_notifier.py tests/test_admin_reset.py -v` — Expected: FAIL (`ModuleNotFoundError: app.notifier`; `can_receive_messages` vẫn False).
- [ ] **Step 3: Implement** theo Interfaces.
- [ ] **Step 4: Run** `pytest -v && ruff check app tests scripts migrations` — Expected: PASS, ruff sạch.
- [ ] **Step 5: Commit** `git commit -m "feat: add Telegram notifier with rate limiting and 403/429 handling"`

---

### Task 9: Web — đăng nhập

**Files:**
- Create: `web/src/lib/auth.ts`, `web/src/components/TelegramLoginButton.tsx`, `web/src/pages/LoginPage.tsx`, `web/src/pages/LoginPage.test.tsx`
- Modify: `web/src/lib/api.ts`, `web/src/lib/api-types.ts` (`npm run gen:api`), `web/src/components/Layout.tsx`, `web/src/App.tsx`

**Interfaces:**
- Consumes: Task 3, Task 7 (OpenAPI).
- Produces (`api.ts`): kiểu `MeOut`, `AuthConfig`, `WatchOut`, `WatchCreate`, `WatchUpdate`; `request<T>` trả `undefined` khi 204; `fetchAuthConfig()`, `fetchMe(): Promise<MeOut | null>` (401 → `null`), `loginTelegram(data: Record<string, unknown>): Promise<MeOut>`, `devLogin(chatId: number): Promise<MeOut>`, `logout(): Promise<void>`, `fetchWatches()`, `createWatch(body: WatchCreate)`, `updateWatch(id: number, body: WatchUpdate)`, `deleteWatch(id: number)`.
- Produces (`auth.ts`): `ME_KEY = ['me']`; `useMe()` = `useQuery({queryKey: ME_KEY, queryFn: fetchMe, staleTime: 60_000, retry: false})`; `safeNext(next: string | null): string` — chỉ nhận chuỗi bắt đầu bằng `/` và không bắt đầu bằng `//`, ngược lại `/me/watches`.
- `TelegramLoginButton({ botUsername, onAuth })`: chèn `<script src="https://telegram.org/js/telegram-widget.js?22">` với `data-telegram-login`, `data-size="large"`, `data-request-access="write"`, `data-onauth="onTelegramAuth(user)"`; gán `window.onTelegramAuth = onAuth`; gỡ khi unmount.
- `LoginPage` (`/login`): `bot_username` null → "Chưa cấu hình đăng nhập Telegram."; `dev_login` → form "Đăng nhập thử (dev)" với ô `chat_id` (label "Telegram chat_id") và nút "Đăng nhập thử". Thành công → `setQueryData(ME_KEY, me)` rồi `navigate(safeNext(searchParams.get('next')))`. Lỗi → hiện `ApiError.message`.
- `Layout`: thêm NavLink "Theo dõi của tôi" (`/me/watches`); bên phải: đã đăng nhập → tên (`first_name ?? username ?? chat_id`) + nút "Đăng xuất" (gọi `logout`, `setQueryData(ME_KEY, null)`, `removeQueries({queryKey: ['watches']})`); chưa → link "Đăng nhập" tới `/login`.
- `App.tsx`: route `login`, `me/watches` (Task 10 tạo trang).

- [ ] **Step 1: Write the failing tests** (`LoginPage.test.tsx`, fetch mock theo URL như `ProductPage.test.tsx`)

```tsx
it('đăng nhập thử rồi chuyển tới trang next', async () => {
  mockFetch({ '/api/auth/config': { bot_username: null, dev_login: true }, '/api/auth/dev-login': { chat_id: 7, username: null, first_name: 'Dev', photo_url: null } })
  renderAt('/login?next=/p/3')
  await userTypes(screen.getByLabelText('Telegram chat_id'), '7')
  fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập thử' }))
  expect(await screen.findByText('trang sản phẩm 3')).toBeInTheDocument()     // route giả /p/:id
  expect(lastBody('/api/auth/dev-login')).toEqual({ chat_id: 7 })
})

it('không cấu hình bot thì báo', async () => {
  mockFetch({ '/api/auth/config': { bot_username: null, dev_login: false } })
  renderAt('/login')
  expect(await screen.findByText('Chưa cấu hình đăng nhập Telegram.')).toBeInTheDocument()
})

it('safeNext chặn chuyển hướng ra ngoài', () => {
  expect(safeNext('/p/3')).toBe('/p/3')
  expect(safeNext('//evil.com')).toBe('/me/watches')
  expect(safeNext('https://evil.com')).toBe('/me/watches')
  expect(safeNext(null)).toBe('/me/watches')
})
```

- [ ] **Step 2: Run** `cd web && npx vitest run src/pages/LoginPage.test.tsx` — Expected: FAIL (không tìm thấy `./LoginPage`).
- [ ] **Step 3: Implement** theo Interfaces (chạy `npm run gen:api` trước).
- [ ] **Step 4: Run** `cd web && npm test && npm run lint && npm run build` — Expected: toàn bộ test PASS, oxlint 0 cảnh báo, build OK.
- [ ] **Step 5: Commit** `git commit -m "feat(web): add Telegram login page and session-aware header"`

---

### Task 10: Web — theo dõi giá

**Files:**
- Create: `web/src/lib/status.ts`, `web/src/components/WatchPanel.tsx`, `web/src/components/WatchPanel.test.tsx`, `web/src/pages/WatchesPage.tsx`, `web/src/pages/WatchesPage.test.tsx`
- Modify: `web/src/lib/format.ts`, `web/src/lib/format.test.ts`, `web/src/pages/ProductPage.tsx`, `web/src/App.tsx`

**Interfaces:**
- Consumes: Task 9.
- Produces (`format.ts`): `parseVndInput(s: string): number | null` (bỏ khoảng trắng, `.`, `,`, `đ`; còn lại phải toàn chữ số và > 0); `targetGap(current: number | null, target: number | null): string | null` — thiếu một trong hai → null; `current <= target` → `"Đã chạm ngưỡng"`; còn lại `"Còn " + formatVnd(current - target)`.
- Produces (`status.ts`): `STATUS_NOTICE` (chuyển từ `ProductPage.tsx`, giữ nguyên chuỗi).
- `WatchPanel({ product })` (trên `/p/:id` khi không `pending`): chưa đăng nhập → link "Đăng nhập để theo dõi giá" tới `/login?next=/p/{id}`; đã đăng nhập → form: ô "Báo khi giá ≤" (`inputMode="numeric"`), checkbox "Báo mỗi khi giá giảm từ 1%", nút "Theo dõi giá" (đã có watch: điền sẵn, nút "Cập nhật", kèm link "Quản lý" tới `/me/watches`). Không điều kiện → "Hãy nhập mức giá hoặc chọn báo khi giá giảm."; số sai → "Mức giá không hợp lệ."; thành công → "Đã lưu theo dõi." và invalidate `['watches']`. Gửi `createWatch` (POST upsert).
- `WatchesPage` (`/me/watches`): chưa đăng nhập → link "Đăng nhập để xem danh sách theo dõi"; rỗng → "Bạn chưa theo dõi sản phẩm nào. Dán link sản phẩm ở trang chủ để bắt đầu."; mỗi watch một thẻ: tên (link `/p/:id`), sàn, giá hiện tại, "Ngưỡng: X" hoặc "Không đặt ngưỡng", "Báo khi giảm" nếu bật, `targetGap`, nhãn "Tạm dừng" khi `!is_active`, `STATUS_NOTICE[product.status]`; nút "Sửa ngưỡng" (ô + "Lưu"/"Hủy" → `updateWatch({target_price})`), "Tạm dừng"/"Bật lại" (`updateWatch({is_active})`), "Xóa" (`window.confirm('Xóa theo dõi sản phẩm này?')` → `deleteWatch`). Lỗi API hiện `ApiError.message`.

- [ ] **Step 1: Write the failing tests**

```ts
// format.test.ts
it('parseVndInput', () => {
  expect(parseVndInput('31.990.000')).toBe(31990000)
  expect(parseVndInput(' 31,990,000 đ ')).toBe(31990000)
  expect(parseVndInput('0')).toBeNull()
  expect(parseVndInput('abc')).toBeNull()
})
it('targetGap', () => {
  expect(targetGap(32_000_000, 30_000_000)).toBe('Còn 2.000.000 đ')
  expect(targetGap(29_000_000, 30_000_000)).toBe('Đã chạm ngưỡng')
  expect(targetGap(null, 1)).toBeNull()
})
```

```tsx
// WatchPanel.test.tsx
it('chưa đăng nhập thì mời đăng nhập', async () => {
  mockFetch({ '/api/me': [401, { detail: 'Bạn cần đăng nhập.' }] })
  renderPanel(PRODUCT_3)
  expect(await screen.findByRole('link', { name: 'Đăng nhập để theo dõi giá' })).toHaveAttribute('href', '/login?next=/p/3')
})
it('gửi ngưỡng đã chuẩn hóa', async () => {
  mockFetch({ '/api/me': ME, '/api/watches': [], 'POST /api/watches': [201, WATCH_3] })
  renderPanel(PRODUCT_3)
  await userTypes(await screen.findByLabelText('Báo khi giá ≤'), '30.000.000')
  fireEvent.click(screen.getByRole('button', { name: 'Theo dõi giá' }))
  expect(await screen.findByText('Đã lưu theo dõi.')).toBeInTheDocument()
  expect(lastBody('POST /api/watches')).toEqual({ product_id: 3, target_price: 30000000, notify_any_drop: false })
})
it('không có điều kiện thì không gửi', async () => {
  mockFetch({ '/api/me': ME, '/api/watches': [] })
  renderPanel(PRODUCT_3)
  fireEvent.click(await screen.findByRole('button', { name: 'Theo dõi giá' }))
  expect(screen.getByText('Hãy nhập mức giá hoặc chọn báo khi giá giảm.')).toBeInTheDocument()
  expect(calls('POST /api/watches')).toBe(0)
})

// WatchesPage.test.tsx
it('hiện khoảng cách tới ngưỡng và tạm dừng', async () => {
  mockFetch({ '/api/me': ME, '/api/watches': [WATCH_3], 'PATCH /api/watches/11': { ...WATCH_3, is_active: false } })
  renderAt('/me/watches')
  expect(await screen.findByText('Còn 1.990.000 đ')).toBeInTheDocument()   // 31.990.000 vs 30.000.000
  fireEvent.click(screen.getByRole('button', { name: 'Tạm dừng' }))
  await waitFor(() => expect(lastBody('PATCH /api/watches/11')).toEqual({ is_active: false }))
})
it('xóa sau khi xác nhận', async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  mockFetch({ '/api/me': ME, '/api/watches': [WATCH_3], 'DELETE /api/watches/11': [204, null] })
  renderAt('/me/watches')
  fireEvent.click(await screen.findByRole('button', { name: 'Xóa' }))
  await waitFor(() => expect(calls('DELETE /api/watches/11')).toBe(1))
})
it('chưa đăng nhập', async () => {
  mockFetch({ '/api/me': [401, { detail: 'Bạn cần đăng nhập.' }] })
  renderAt('/me/watches')
  expect(await screen.findByRole('link', { name: 'Đăng nhập để xem danh sách theo dõi' })).toBeInTheDocument()
})
```

- [ ] **Step 2: Run** `cd web && npx vitest run src/lib/format.test.ts src/components/WatchPanel.test.tsx src/pages/WatchesPage.test.tsx` — Expected: FAIL (thiếu export / module).
- [ ] **Step 3: Implement** theo Interfaces (helper test `mockFetch` theo khóa `"METHOD path"` hoặc `path` cho GET, có thể đặt ở `web/src/test/fetch.ts` dùng chung với `LoginPage.test.tsx`).
- [ ] **Step 4: Run** `cd web && npm test && npm run lint && npm run build` — Expected: PASS, 0 cảnh báo, build OK.
- [ ] **Step 5: Commit** `git commit -m "feat(web): add watch panel on product page and My Watches page"`

---

### Task 11: GitOps — notifier, cấu hình đăng nhập, alert

**Files (repo `price-bot-gitops`, nhánh `feat/phase3-accounts` tách từ `origin/main`):**
- Create: `charts/price-bot/templates/notifier.yaml`
- Modify: `templates/api.yaml`, `templates/product-worker.yaml`, `templates/monitoring.yaml`, `values.yaml`, `scripts/check_chart.py`, `README.md`

**Interfaces:**
- `values.yaml` thêm:
  ```yaml
  publicBaseUrl: "" # vd http://pricebot.local:30080 — link "Lịch sử giá" trong tin Telegram
  auth:
    devLogin: false   # chỉ bật ở cụm dev; API từ chối khởi động nếu env=production
    botUsername: ""   # username bot (không @) cho Telegram Login Widget
    cookieSecure: false # true khi có HTTPS
  notifier:
    enabled: false
    resources: {requests: {cpu: "20m", memory: "64Mi"}, limits: {cpu: "200m", memory: "128Mi"}}
  ```
- `api.yaml` env: `AUTH_DEV_LOGIN`, `TELEGRAM_BOT_USERNAME`, `COOKIE_SECURE` (đều `| quote`).
- `product-worker.yaml` env: `PUBLIC_BASE_URL`.
- `notifier.yaml` (khi `notifier.enabled`): Service `price-bot-notifier` (cổng `http-metrics` 8000) + Deployment `price-bot-notifier`, `sync-wave: "1"`, `replicas: 1`, `strategy: Recreate` (không có hai notifier cùng gửi lúc rollout), `command: ["python", "-m", "app.notifier"]`, `envFrom` secret, `include "price-bot.queueEnv"`, `terminationGracePeriodSeconds: 30`.
- `monitoring.yaml`: ServiceMonitor thêm `price-bot-notifier`; alert:
  ```yaml
  - alert: NotifierFailing
    expr: |
      sum(increase(notifications_sent_total{result=~"error|transient"}[15m])) > 3
      unless sum(increase(notifications_sent_total{result="ok"}[15m])) > 0
    for: 15m
    labels: {severity: warning}
    annotations: {summary: "Notifier gửi Telegram lỗi liên tục 15 phút, không tin nào thành công"}
  ```
- `check_chart.py`: `check_phase3()` render với cờ ghi rõ (`notifier.enabled=true|false`, `auth.devLogin=true`) và kiểm: notifier tắt → không có Deployment/Service; bật → wave 1, `Recreate`, `replicas == 1`, lệnh đúng, có env `REDIS_QUEUE_URL`; api có `AUTH_DEV_LOGIN == "true"` khi `auth.devLogin=true`; worker có `PUBLIC_BASE_URL`; ServiceMonitor chọn `price-bot-notifier`; có alert `NotifierFailing`.
- README: mục notifier; mục "Đăng nhập" (bật `auth.devLogin` ở cụm dev, đặt `auth.botUsername`, Widget chỉ chạy trên domain đã `/setdomain`).

- [ ] **Step 1: Write the failing check** — thêm `check_phase3` vào `check_chart.py` như Interfaces.
- [ ] **Step 2: Run** `python scripts/check_chart.py` — Expected: FAIL (`thiếu Deployment price-bot-notifier` …).
- [ ] **Step 3: Implement** template/values/README.
- [ ] **Step 4: Run** `python scripts/check_chart.py` — Expected: `OK`; `helm template charts/price-bot --set notifier.enabled=true --set productWorker.enabled=true --set scheduler.enabled=true | kubeconform -strict -ignore-missing-schemas -summary` — Expected: không lỗi.
- [ ] **Step 5: Commit** `git commit -m "feat: deploy Telegram notifier and login settings (feature-flagged)"`
