# Giai đoạn 1 — Nền móng (API + Web + Migration + Redis hàng đợi) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Đưa website đầu tiên lên cụm: FastAPI + React hiển thị trang Thị trường (vàng/BTC) từ dữ liệu `price_history` sẵn có, kèm Alembic, Redis hàng đợi, Ingress và CI build 2 image — không làm gián đoạn bot đang chạy.

**Architecture:** Thêm tiến trình `app.api` (FastAPI, cùng image Python) và thư mục `web/` (React → nginx, image riêng). Schema chuyển sang Alembic, chạy bằng Job hook của ArgoCD theo sync-wave (DB → migrate → app). Chart gitops thêm api/web/ingress/redis-queue, bật dần bằng cờ `enabled` để triển khai không bị vỡ khi image chưa tồn tại.

**Tech Stack:** Python 3.12, FastAPI, uvicorn, asyncpg, redis.asyncio, Alembic + SQLAlchemy + psycopg 3 (chỉ cho migration), pytest; React + TypeScript + Vite, React Router, TanStack Query, Recharts, Tailwind CSS v4, Vitest; Helm, ArgoCD, Ingress-NGINX, GitHub Actions, yq, Trivy.

**Spec:** `docs/superpowers/specs/2026-12-09-product-price-tracker-design.md` (mục 6.1 Migration, 6.3 redis-queue, 6.5 API market/health, 6.7 trang Thị trường, 6.9, 6.10, 6.11, 6.12 giai đoạn 1).

Đường dẫn trong plan tính từ `E:\price-bot\` (hai repo: `price-bot-app/`, `price-bot-gitops/`).

## Global Constraints

- Không làm hỏng bot/crawler hiện tại: bảng `users`, `price_rules`, `keyword_rules`, `price_history` và dữ liệu phải giữ nguyên.
- Migration chỉ thêm, tương thích ngược với code cũ đang chạy.
- Không đưa secret vào Git; dùng `price-bot-secret` đã có.
- Định dạng tiền: `95.000.000 đ` (dấu chấm phân cách nghìn, khoảng trắng, `đ`) — khớp `fmt_vnd` hiện có.
- Giao diện tiếng Việt, responsive điện thoại.
- Ngân sách tài nguyên thành phần mới: tổng requests ≤ ~1GB RAM / 1 CPU; pod Python limits ≤ 256Mi; `redis-queue` maxmemory `64mb`, `appendonly yes`, `maxmemory-policy noeviction`.
- API dưới tiền tố `/api`; Ingress: `/api` → api, `/` → web.
- CI: dùng `yq` (không dùng `sed`) để sửa `.image.tag` và `.web.image.tag`; Trivy chỉ báo cáo, không chặn build.
- Làm việc trên nhánh `feat/phase1-foundation` ở cả hai repo; không push khi chưa được chủ dự án đồng ý.

## Review Focus

1. **Cụm mới tinh (khôi phục DR / chuyển VPS):** migration không được chạy trước khi Postgres tồn tại — dùng sync-wave (postgres/redis `-1`, migrate hook `0`, ứng dụng `1`) thay vì PreSync. Kiểm tra ở Task 7.
2. **DB đang có dữ liệu thật:** baseline Alembic phải chạy trên DB cũ mà không mất/sửa dữ liệu. Test ở Task 2.
3. **Redis cache trống hoặc Redis sập:** `/api/market` phải lấy từ Postgres thay vì trả 500. Test ở Task 4.
4. **Chưa có dữ liệu giá (cài mới):** `/api/market` trả danh sách rỗng, `spread_sjc_world: null`; history trả `[]`; web hiển thị trạng thái trống. Test ở Task 4 và Task 5.
5. **Mở thẳng / F5 tại `/market` và deploy bản web mới:** nginx trả `index.html` cho mọi route SPA; `index.html` không bị cache, asset có hash cache dài hạn. Kiểm tra ở Task 5.

---

### Task 1: Bộ công cụ test & lint cho repo app

**Files:**
- Create: `price-bot-app/requirements-dev.txt`, `price-bot-app/pyproject.toml`, `price-bot-app/docker-compose.test.yml`, `price-bot-app/tests/__init__.py`, `price-bot-app/tests/conftest.py`, `price-bot-app/tests/test_smoke.py`
- Modify: `price-bot-app/app/worker.py:1-12` (import trùng), các file khác nếu ruff báo

**Interfaces:**
- Produces: fixture `fresh_db_url` (str, DSN `postgresql://` tới một database rỗng tạo riêng cho test, tự xóa sau test), fixture `redis_url` (str, đã `FLUSHDB` trước test). Skip nếu thiếu env `TEST_DATABASE_URL` / `TEST_REDIS_URL`.

- [ ] **Step 1: Tạo nhánh** `git checkout -b feat/phase1-foundation` trong `price-bot-app` và `price-bot-gitops`.
- [ ] **Step 2: Thêm file cấu hình**
  - `requirements-dev.txt`: `-r requirements.txt`, `pytest==8.3.4`, `pytest-asyncio==0.25.0`, `ruff==0.8.4`.
  - `pyproject.toml`: `[tool.ruff] line-length = 120`, `[tool.ruff.lint] select = ["E","F"]`, `ignore = ["E501"]`; `[tool.pytest.ini_options] asyncio_mode = "auto"`, `asyncio_default_fixture_loop_scope = "function"`, `testpaths = ["tests"]`.
  - `docker-compose.test.yml`: `postgres:16-alpine` (POSTGRES_PASSWORD=test, cổng `55432:5432`), `redis:7-alpine` (cổng `56379:6379`).
  - `conftest.py`: `fresh_db_url` kết nối `TEST_DATABASE_URL` bằng asyncpg, `CREATE DATABASE test_<uuid hex>`, yield DSN cùng host với tên DB mới, cuối cùng `DROP DATABASE ... WITH (FORCE)`.
- [ ] **Step 3: Viết test smoke** `tests/test_smoke.py`:

```python
import asyncpg

async def test_fresh_db_is_empty(fresh_db_url):
    conn = await asyncpg.connect(fresh_db_url)
    try:
        n = await conn.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname='public'")
    finally:
        await conn.close()
    assert n == 0
```

- [ ] **Step 4: Chạy** `docker compose -f docker-compose.test.yml up -d`, rồi với `TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/postgres TEST_REDIS_URL=redis://localhost:56379/15` chạy `pytest -v`. Expected: PASS.
- [ ] **Step 5: Chạy** `ruff check app tests`; sửa lỗi (dự kiến F811 import trùng `collect_all_feeds` trong `app/worker.py`). Expected: `All checks passed!`
- [ ] **Step 6: Commit** `chore: add pytest/ruff tooling and test fixtures`

---

### Task 2: Alembic baseline, bỏ tạo schema lúc khởi động

**Files:**
- Create: `price-bot-app/alembic.ini`, `price-bot-app/migrations/env.py`, `price-bot-app/migrations/script.py.mako`, `price-bot-app/migrations/versions/0001_baseline.py`, `price-bot-app/app/db_migrations.py`, `price-bot-app/tests/test_migrations.py`
- Modify: `price-bot-app/requirements.txt` (thêm `alembic==1.14.0`, `SQLAlchemy==2.0.36`, `psycopg[binary]==3.2.3`), `price-bot-app/app/db.py` (bỏ `SCHEMA_SQL` khỏi `create_db_pool`, thêm tham số), `price-bot-app/Dockerfile` (copy `alembic.ini`, `migrations/`)

**Interfaces:**
- Produces:
  - `app.db_migrations.to_sqlalchemy_url(database_url: str) -> str` — đổi `postgresql://`, `postgres://`, `postgresql+asyncpg://` thành `postgresql+psycopg://`, giữ nguyên phần còn lại.
  - `app.db_migrations.upgrade_to_head(database_url: str) -> None` — chạy `alembic upgrade head` bằng API Python với `alembic.ini` ở gốc repo (đường dẫn tính từ `__file__`).
  - `app.db.create_db_pool(dsn: str | None = None, retries: int = 15, delay: float = 3.0)` và `create_redis_client(url: str | None = None, retries: int = 15, delay: float = 2.0)` — `None` thì dùng `settings`.
  - Lệnh production: `alembic upgrade head` (WORKDIR `/code`).

- [ ] **Step 1: Viết test thất bại** `tests/test_migrations.py`:

```python
import asyncpg, pytest
from app.db_migrations import to_sqlalchemy_url, upgrade_to_head

LEGACY_SQL = """<chép nguyên SCHEMA_SQL hiện tại của app/db.py>"""

@pytest.mark.parametrize("src", [
    "postgresql://u:p@h:5432/d", "postgres://u:p@h:5432/d", "postgresql+asyncpg://u:p@h:5432/d"])
def test_to_sqlalchemy_url(src):
    assert to_sqlalchemy_url(src) == "postgresql+psycopg://u:p@h:5432/d"

async def _tables(url):
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname='public'")
        return {r["tablename"] for r in rows}
    finally:
        await conn.close()

async def test_upgrade_empty_db_creates_baseline(fresh_db_url):
    upgrade_to_head(fresh_db_url)
    assert {"users", "price_rules", "keyword_rules", "price_history", "alembic_version"} <= await _tables(fresh_db_url)

async def test_upgrade_legacy_db_keeps_data(fresh_db_url):
    conn = await asyncpg.connect(fresh_db_url)
    await conn.execute(LEGACY_SQL)
    await conn.execute("INSERT INTO price_history (symbol, buy_price, sell_price) VALUES ('vang_sjc', 1, 2)")
    await conn.close()
    upgrade_to_head(fresh_db_url)
    upgrade_to_head(fresh_db_url)  # chạy lại không lỗi
    conn = await asyncpg.connect(fresh_db_url)
    assert await conn.fetchval("SELECT count(*) FROM price_history") == 1
    await conn.close()
```

- [ ] **Step 2: Chạy** `pytest tests/test_migrations.py -v`. Expected: FAIL (`ModuleNotFoundError: app.db_migrations`).
- [ ] **Step 3: Cài đặt**
  - `0001_baseline.py`: `revision = "0001"`, `down_revision = None`; `upgrade()` chạy bản sao **đóng băng** của `SCHEMA_SQL` (các lệnh `IF NOT EXISTS`, tách từng câu bằng `op.execute`); `downgrade()` để trống kèm comment "baseline không xóa bảng dữ liệu thật".
  - `env.py`: URL = `config.attributes.get("database_url") or settings.DATABASE_URL`, đưa qua `to_sqlalchemy_url`; chỉ online mode; `target_metadata = None`.
  - `upgrade_to_head`: tạo `Config(<repo>/alembic.ini)`, đặt `config.attributes["database_url"]`, gọi `command.upgrade(config, "head")`.
  - `db.py`: xóa `SCHEMA_SQL` và `conn.execute(SCHEMA_SQL)`; `create_db_pool` chỉ kiểm tra `SELECT 1`.
  - Dockerfile: thêm `COPY alembic.ini ./` và `COPY migrations/ ./migrations/`.
- [ ] **Step 4: Chạy** `pytest -v`. Expected: tất cả PASS.
- [ ] **Step 5: Kiểm tra image** `docker build -t pricebot-app:test .` rồi `docker run --rm --network host -e DATABASE_URL=<fresh test db url> pricebot-app:test alembic upgrade head`. Expected: log `Running upgrade  -> 0001`.
- [ ] **Step 6: Commit** `feat: manage schema with alembic baseline`

---

### Task 3: Khung FastAPI — health, ready, metrics

**Files:**
- Create: `price-bot-app/app/api/__init__.py`, `app/api/__main__.py`, `app/api/main.py`, `app/api/deps.py`, `app/api/routes/__init__.py`, `app/api/routes/health.py`, `tests/test_api_health.py`
- Modify: `requirements.txt` (thêm `fastapi==0.115.6`, `uvicorn[standard]==0.34.0`, `prometheus-fastapi-instrumentator==7.0.0`), `app/config.py` (thêm `ENV = os.getenv("ENV", "dev")`, `API_PORT = int(os.getenv("API_PORT", "8080"))`)

**Interfaces:**
- Consumes: `create_db_pool(dsn)`, `create_redis_client(url)` (Task 2).
- Produces:
  - `app.api.main.create_app(database_url: str | None = None, redis_url: str | None = None) -> FastAPI`; biến module `app = create_app()` cho uvicorn. Lifespan đặt `app.state.pool`, `app.state.redis`, đóng khi tắt.
  - `app.api.deps.get_pool(request) -> asyncpg.Pool`, `get_redis(request) -> redis.asyncio.Redis`.
  - `GET /healthz` → 200 `{"status":"ok"}`; `GET /readyz` → 200 `{"status":"ok"}` hoặc 503 `{"status":"fail","checks":{"db":bool,"redis":bool}}`; `GET /metrics` (instrumentator, không nằm dưới `/api`).
  - `python -m app.api` chạy uvicorn `app.api.main:app` tại `0.0.0.0:settings.API_PORT`.
  - API **không** gọi `settings.validate()` (không cần BOT_TOKEN).

- [ ] **Step 1: Viết test thất bại** `tests/test_api_health.py`, dùng `httpx.AsyncClient(transport=ASGITransport(app))` bên trong `app.router.lifespan_context(app)`:

```python
async def test_healthz(api_client):           # fixture: create_app(fresh_db_url, redis_url)
    r = await api_client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}

async def test_readyz_ok(api_client):
    r = await api_client.get("/readyz")
    assert r.status_code == 200

async def test_readyz_fails_when_redis_down(api_client, app_obj):
    await app_obj.state.redis.aclose()
    app_obj.state.redis = redis.asyncio.from_url("redis://localhost:1/0")
    r = await api_client.get("/readyz")
    assert r.status_code == 503 and r.json()["checks"]["redis"] is False

async def test_metrics_exposed(api_client):
    r = await api_client.get("/metrics")
    assert r.status_code == 200 and "http_request" in r.text
```

  Fixture `api_client`/`app_obj` đặt trong `tests/conftest.py`, gọi `upgrade_to_head(fresh_db_url)` trước khi tạo app.
- [ ] **Step 2: Chạy** `pytest tests/test_api_health.py -v`. Expected: FAIL (không có `app.api`).
- [ ] **Step 3: Cài đặt** theo Interfaces. readyz: `SELECT 1` qua pool và `redis.ping()`, mỗi kiểm tra bọc try/except riêng, timeout 2 giây.
- [ ] **Step 4: Chạy** `pytest -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: add FastAPI service with health and metrics`

---

### Task 4: API Thị trường + xuất OpenAPI

**Files:**
- Create: `price-bot-app/app/api/schemas.py`, `app/api/market.py`, `app/api/routes/market.py`, `scripts/export_openapi.py`, `openapi.json`, `tests/test_market.py`
- Modify: `app/api/main.py` (gắn router market)

**Interfaces:**
- Consumes: `get_pool`, `get_redis` (Task 3); `app.db.get_cached_prices(redis)`; `app.crawlers.SUPPORTED_SYMBOLS`.
- Produces (pydantic trong `schemas.py`):
  - `Quote(symbol: str, name: str, buy_price: int, sell_price: int, unit: str | None)`
  - `MarketResponse(quotes: list[Quote], spread_sjc_world: int | None, source: Literal["cache","db","none"])`
  - `HistoryPoint(t: datetime, buy: int, sell: int)`; `HistoryResponse(symbol: str, range: str, points: list[HistoryPoint])`
- Produces (`market.py`):
  - `RANGES: dict[str, tuple[timedelta | None, timedelta | None]]` = `{"1d": (1 ngày, None), "7d": (7 ngày, 1 giờ), "30d": (30 ngày, 4 giờ), "90d": (90 ngày, 12 giờ), "all": (None, 1 ngày)}` — (khoảng lùi, kích thước bucket; `None` bucket = điểm thô).
  - `compute_spread(quotes: list[Quote]) -> int | None` = `sell(vang_sjc) - sell(xau_vnd)`, `None` nếu thiếu một trong hai.
  - `async get_latest_quotes(pool, redis) -> tuple[list[Quote], str]` — ưu tiên Redis `prices:latest_all`; Redis lỗi/trống → `SELECT DISTINCT ON (symbol) ... ORDER BY symbol, recorded_at DESC`, `name` lấy từ `SUPPORTED_SYMBOLS` (thiếu thì dùng chính symbol), `unit=None`; không có gì → `([], "none")`.
  - `async get_history(pool, symbol: str, range_key: str) -> list[HistoryPoint]` — có bucket thì dùng `date_bin($bucket, recorded_at, TIMESTAMPTZ '2000-01-01')`, `ROUND(AVG(...))::bigint`, sắp tăng dần theo thời gian.
- Routes: `GET /api/market` → `MarketResponse`; `GET /api/market/{symbol}/history?range=7d` (mặc định `7d`) → `HistoryResponse`; symbol ngoài `SUPPORTED_SYMBOLS` → 404; range ngoài `RANGES` → 422.
- `python scripts/export_openapi.py` ghi `openapi.json` (sort keys, indent 2) ở gốc repo.

- [ ] **Step 1: Viết test thất bại** `tests/test_market.py`:

```python
def test_compute_spread():
    q = lambda s, p: Quote(symbol=s, name=s, buy_price=p, sell_price=p, unit=None)
    assert compute_spread([q("vang_sjc", 120_000_000), q("xau_vnd", 100_000_000)]) == 20_000_000
    assert compute_spread([q("vang_sjc", 1)]) is None

async def test_market_empty_install(api_client):
    r = await api_client.get("/api/market")
    assert r.json() == {"quotes": [], "spread_sjc_world": None, "source": "none"}

async def test_market_from_cache(api_client, app_obj):
    await cache_latest_prices(app_obj.state.redis, [
        {"symbol": "vang_sjc", "name": "Vàng SJC (VN)", "buy_price": 118, "sell_price": 120, "unit": "VND/lượng", "source_url": "x"},
        {"symbol": "xau_vnd", "name": "Vàng Thế Giới quy đổi", "buy_price": 100, "sell_price": 100, "unit": "VND/lượng", "source_url": "x"}])
    body = (await api_client.get("/api/market")).json()
    assert body["source"] == "cache" and body["spread_sjc_world"] == 20

async def test_market_falls_back_to_db_when_redis_down(api_client, app_obj, seed_prices):
    app_obj.state.redis = redis.asyncio.from_url("redis://localhost:1/0")
    body = (await api_client.get("/api/market")).json()
    assert body["source"] == "db"
    assert {q["symbol"] for q in body["quotes"]} == {"vang_sjc", "xau_vnd"}
    assert next(q for q in body["quotes"] if q["symbol"] == "vang_sjc")["sell_price"] == 121  # bản ghi mới nhất

async def test_history_buckets_7d(api_client, seed_prices):
    body = (await api_client.get("/api/market/vang_sjc/history?range=7d")).json()
    assert body["range"] == "7d" and len(body["points"]) >= 1
    ts = [p["t"] for p in body["points"]]; assert ts == sorted(ts)

async def test_history_empty_symbol(api_client):
    assert (await api_client.get("/api/market/btc_vnd/history?range=30d")).json()["points"] == []

async def test_history_unknown_symbol_404(api_client):
    assert (await api_client.get("/api/market/abc/history")).status_code == 404

async def test_history_bad_range_422(api_client):
    assert (await api_client.get("/api/market/vang_sjc/history?range=2y")).status_code == 422
```

  Fixture `seed_prices` (conftest): chèn `price_history` cho `vang_sjc` (120 lúc now()-2h, 121 lúc now()-1m) và `xau_vnd` (100 lúc now()-1m).
- [ ] **Step 2: Chạy** `pytest tests/test_market.py -v`. Expected: FAIL (import lỗi).
- [ ] **Step 3: Cài đặt** theo Interfaces; Redis lỗi trong `get_latest_quotes` bắt `Exception` và ghi log warning.
- [ ] **Step 4: Chạy** `pytest -v`. Expected: PASS.
- [ ] **Step 5: Sinh OpenAPI** `python scripts/export_openapi.py`; kiểm tra `openapi.json` có `/api/market` và `/api/market/{symbol}/history`.
- [ ] **Step 6: Commit** `feat: add market API endpoints and openapi export`

---

### Task 5: Frontend React — trang Thị trường

**Files:**
- Create: `price-bot-app/web/` (Vite react-ts), cụ thể: `web/package.json`, `web/vite.config.ts` (plugin react + `@tailwindcss/vite`, proxy `/api` → `http://localhost:8080`, cấu hình vitest `environment: "jsdom"`), `web/src/main.tsx`, `web/src/App.tsx`, `web/src/index.css` (`@import "tailwindcss";`), `web/src/lib/api-types.ts` (sinh tự động), `web/src/lib/api.ts`, `web/src/lib/format.ts`, `web/src/components/Layout.tsx`, `web/src/components/QuoteCard.tsx`, `web/src/components/PriceChart.tsx`, `web/src/pages/MarketPage.tsx`, `web/src/lib/format.test.ts`, `web/src/pages/MarketPage.test.tsx`, `web/nginx.conf`, `web/Dockerfile`, `web/.dockerignore`
- Modify: `price-bot-app/.gitignore` (thêm `node_modules/`, `web/dist/`)

**Interfaces:**
- Consumes: `openapi.json` (Task 4) — `npm run gen:api` = `openapi-typescript ../openapi.json -o src/lib/api-types.ts`.
- Produces:
  - `format.ts`: `formatVnd(n: number): string` → `"95.000.000 đ"`; `formatSigned(n: number): string` → `"+20.000.000 đ"` / `"-1.000 đ"`.
  - `api.ts`: `fetchMarket(): Promise<MarketResponse>`, `fetchHistory(symbol: string, range: RangeKey): Promise<HistoryResponse>`; `type RangeKey = "1d" | "7d" | "30d" | "90d" | "all"`; lỗi HTTP → throw `Error`.
  - Routes: `/` → `<Navigate to="/market" replace />`; `/market` → `MarketPage`; còn lại → trang "Không tìm thấy".
  - npm scripts: `dev`, `build` (`tsc -b && vite build`), `lint` (eslint của template Vite), `test` (`vitest run`), `gen:api`.

- [ ] **Step 1: Scaffold** `npm create vite@latest web -- --template react-ts`; cài `react-router-dom @tanstack/react-query recharts tailwindcss @tailwindcss/vite`, dev: `vitest jsdom @testing-library/react @testing-library/jest-dom openapi-typescript`. Chạy `npm run gen:api`.
- [ ] **Step 2: Viết test thất bại**

`format.test.ts`:
```ts
expect(formatVnd(95000000)).toBe("95.000.000 đ");
expect(formatVnd(0)).toBe("0 đ");
expect(formatSigned(20000000)).toBe("+20.000.000 đ");
expect(formatSigned(-1000)).toBe("-1.000 đ");
```

`MarketPage.test.tsx` (mock `fetch` bằng `vi.stubGlobal`, bọc `QueryClientProvider` + `MemoryRouter`; mock `recharts` `ResponsiveContainer` để jsdom có kích thước):
- dữ liệu có `vang_sjc` sell 120.000.000 và `xau_vnd` 100.000.000, spread 20.000.000 → thấy text `"120.000.000 đ"` và `"Chênh lệch SJC − Thế giới"` kèm `"+20.000.000 đ"`.
- `{"quotes":[],"spread_sjc_world":null,"source":"none"}` → thấy `"Chưa có dữ liệu giá"`, không có thẻ chênh lệch.
- `fetch` trả 500 → thấy `"Không tải được dữ liệu"`.
- [ ] **Step 3: Chạy** `npm test`. Expected: FAIL.
- [ ] **Step 4: Cài đặt**
  - `MarketPage`: lưới `QuoteCard` (tên, giá bán đậm; nếu mua ≠ bán thì hiện "Mua … | Bán …"), thẻ "Chênh lệch SJC − Thế giới" khi `spread_sjc_world !== null`, chọn mã (mặc định mã đầu tiên) + tab khoảng thời gian `1N | 7N | 30N | 90N | Tất cả` (mặc định 7N), `PriceChart` (Recharts `LineChart` hai đường mua/bán; khi mua = bán chỉ một đường; trục Y định dạng triệu). `refetchInterval` 60s cho `/api/market`.
  - `Layout`: header "Price Bot" + link "Thị trường"; nội dung `max-w-5xl`, dùng được ở màn hình 360px.
- [ ] **Step 5: Chạy** `npm test && npm run lint && npm run build`. Expected: PASS, build ra `dist/`.
- [ ] **Step 6: nginx + Dockerfile**
  - `web/Dockerfile`: stage `node:22-alpine` (`npm ci`, `npm run build`) → `nginxinc/nginx-unprivileged:1.27-alpine`, copy `dist/` vào `/usr/share/nginx/html`, copy `nginx.conf` vào `/etc/nginx/conf.d/default.conf`, `EXPOSE 8080`.
  - `nginx.conf`: `listen 8080`; `location /assets/ { add_header Cache-Control "public, max-age=31536000, immutable"; try_files $uri =404; }`; `location / { add_header Cache-Control "no-cache"; try_files $uri $uri/ /index.html; }`; `location = /healthz { return 200 "ok"; }`.
- [ ] **Step 7: Kiểm tra (Review Focus 5)** `docker build -t pricebot-web:test web && docker run -d -p 18080:8080 --name pbw pricebot-web:test`; rồi:
  - `curl -si localhost:18080/market` → `200`, có `<div id="root">`, header `Cache-Control: no-cache`.
  - `curl -si localhost:18080/assets/<file .js trong dist>` → `Cache-Control: public, max-age=31536000, immutable`.
  - `docker rm -f pbw`.
- [ ] **Step 8: Commit** `feat: add React web app with market page`

---

### Task 6: CI — test, build 2 image, cập nhật gitops bằng yq

**Files:**
- Modify: `price-bot-app/.github/workflows/ci.yaml` (viết lại)
- Modify: `price-bot-app/README.md` (cấu trúc mới, cách chạy test/dev)

**Interfaces:**
- Consumes: `requirements-dev.txt`, `docker-compose.test.yml` env names (Task 1), `scripts/export_openapi.py` (Task 4), npm scripts (Task 5).
- Produces: image `ghcr.io/<owner>/price-bot-app:<sha>` và `ghcr.io/<owner>/price-bot-web:<sha>`; commit vào `price-bot-gitops` cập nhật `.image.tag` và/hoặc `.web.image.tag` (+ `.web.image.repository`).

- [ ] **Step 1: Viết workflow**
  - Trigger: `push` lên `main` và `pull_request`.
  - Job `changes`: `dorny/paths-filter@v3`; `app` = `app/**, migrations/**, alembic.ini, requirements*.txt, Dockerfile`; `web` = `web/**, openapi.json`.
  - Job `test-python`: services `postgres:16-alpine` (POSTGRES_PASSWORD=test) và `redis:7-alpine` có health check; Python 3.12; `pip install -r requirements-dev.txt`; `ruff check app tests scripts`; `pytest -v` với `TEST_DATABASE_URL=postgresql://postgres:test@localhost:5432/postgres`, `TEST_REDIS_URL=redis://localhost:6379/15`; `python scripts/export_openapi.py && git diff --exit-code openapi.json` (OpenAPI phải được commit đúng).
  - Job `test-web`: Node 22, `working-directory: web`; `npm ci`, `npm run gen:api && git diff --exit-code src/lib/api-types.ts`, `npm run lint`, `npm test`, `npm run build`.
  - Job `build`: chỉ khi `push` lên `main`, `needs: [changes, test-python, test-web]`; build/push image app nếu `changes.app`, image web (context `web`) nếu `changes.web`; tag `<sha_short>` + `latest`; Trivy (`aquasecurity/trivy-action`, `severity: CRITICAL,HIGH`, `exit-code: 0`) cho từng image vừa build.
  - Bước cập nhật gitops: checkout `price-bot-gitops` bằng `GITOPS_TOKEN`; `yq -i '.image.repository = "ghcr.io/<owner_lc>/price-bot-app" | .image.tag = "<sha>"'` nếu app build; `yq -i '.web.image.repository = "ghcr.io/<owner_lc>/price-bot-web" | .web.image.tag = "<sha>"'` nếu web build; commit + push nếu có diff (giữ thông điệp `chore: update images to <sha>`).
- [ ] **Step 2: Kiểm tra cú pháp** `docker run --rm -v "$PWD":/repo -w /repo rhysd/actionlint:latest`. Expected: không có lỗi.
- [ ] **Step 3: Kiểm tra lệnh yq trên bản sao** `values.yaml` của gitops (sau Task 8) bằng `docker run --rm -v ...:/w mikefarah/yq ...`: chỉ `.image.tag` hoặc `.web.image.tag` đổi, comment được giữ.
- [ ] **Step 4: Commit** `ci: test, build app and web images, update gitops with yq`

---

### Task 7: Gitops — redis-queue, thứ tự sync-wave, Job migrate

**Files:**
- Create: `price-bot-gitops/charts/price-bot/templates/redis-queue.yaml`, `templates/migrate-job.yaml`
- Modify: `templates/postgres.yaml`, `templates/redis.yaml` (annotation `argocd.argoproj.io/sync-wave: "-1"` trên StatefulSet/Deployment và Service), `templates/bot-deployment.yaml`, `templates/crawler-cronjob.yaml` (sync-wave `"1"`), `values.yaml`

**Interfaces:**
- Produces: Service `redis-queue:6379`; values `redisQueue.*`, `migrations.*`.

- [ ] **Step 1: values.yaml** thêm:

```yaml
env: dev

migrations:
  enabled: false   # bật sau khi image app có Alembic đã được build
  resources:
    requests: { cpu: "50m", memory: "128Mi" }
    limits: { cpu: "300m", memory: "256Mi" }

redisQueue:
  image: redis:7-alpine
  storage: 256Mi
  maxmemory: 64mb
  resources:
    requests: { cpu: "25m", memory: "48Mi" }
    limits: { cpu: "100m", memory: "96Mi" }
```

- [ ] **Step 2: redis-queue.yaml**: Service + StatefulSet 1 replica, `serviceName: redis-queue`, sync-wave `"-1"`, lệnh `redis-server --appendonly yes --maxmemory {{ .Values.redisQueue.maxmemory }} --maxmemory-policy noeviction`, PVC `volumeClaimTemplates` `{{ .Values.redisQueue.storage }}` gắn `/data`, readiness/liveness `redis-cli ping`.
- [ ] **Step 3: migrate-job.yaml** (bọc trong `{{- if .Values.migrations.enabled }}`): Job `price-bot-migrate`, annotations `argocd.argoproj.io/hook: Sync`, `argocd.argoproj.io/hook-delete-policy: BeforeHookCreation`, `argocd.argoproj.io/sync-wave: "0"`; image app; lệnh `["alembic", "upgrade", "head"]`; `envFrom` secret; `backoffLimit: 6`, `activeDeadlineSeconds: 600`, `restartPolicy: Never`.
- [ ] **Step 4: Kiểm tra (Review Focus 1)** chạy
  - `docker run --rm -v "$PWD":/w -w /w alpine/helm:3.16.3 lint charts/price-bot`
  - `docker run --rm -v "$PWD":/w -w /w alpine/helm:3.16.3 template t charts/price-bot --set migrations.enabled=true > /tmp/out.yaml`

  Expected: lint không có lỗi. Trong output: postgres, redis và redis-queue có sync-wave `-1`; Job migrate có `hook: Sync` và wave `0`; bot và crawler có wave `1`. Khi `migrations.enabled=false` thì không có Job.
- [ ] **Step 5: Commit** `feat: add redis-queue, migration job and sync waves`

---

### Task 8: Gitops — api, web, ingress, giám sát

**Files:**
- Create: `templates/api.yaml`, `templates/web.yaml`, `templates/ingress.yaml`
- Modify: `templates/monitoring.yaml`, `values.yaml`, `price-bot-gitops/README.md`

**Interfaces:**
- Consumes: lệnh `python -m app.api` cổng 8080, `/healthz`, `/readyz`, `/metrics` (Task 3); image web cổng 8080, `/healthz` (Task 5); khóa values do CI sửa: `.image.tag`, `.web.image.repository`, `.web.image.tag` (Task 6).

- [ ] **Step 1: values.yaml** thêm:

```yaml
api:
  enabled: false
  replicas: 1
  resources:
    requests: { cpu: "50m", memory: "128Mi" }
    limits: { cpu: "300m", memory: "256Mi" }

web:
  enabled: false
  image:
    repository: ghcr.io/nguyengiap48/price-bot-web
    tag: pending
  resources:
    requests: { cpu: "10m", memory: "32Mi" }
    limits: { cpu: "100m", memory: "64Mi" }

ingress:
  enabled: false
  className: nginx
  host: pricebot.local
  tls: {}   # ví dụ { secretName: pricebot-tls } khi có cert-manager
```

- [ ] **Step 2: api.yaml** (`if .Values.api.enabled`):
  - Service `price-bot-api`, label `app: price-bot-api`, cổng tên `http-metrics` 8080. Tên `http-metrics` để ServiceMonitor hiện có scrape được `/metrics`.
  - Deployment sync-wave `"1"`, lệnh `["python","-m","app.api"]`, `envFrom` secret, env `ENV={{ .Values.env }}`.
  - readinessProbe `GET /readyz`, livenessProbe `GET /healthz` (initialDelay 10s), RollingUpdate `maxUnavailable: 0`.
- [ ] **Step 3: web.yaml** (`if .Values.web.enabled`): Service `price-bot-web` cổng `http` 8080; Deployment wave `"1"`, image `{{ .Values.web.image.repository }}:{{ .Values.web.image.tag }}`, probe `GET /healthz`.
- [ ] **Step 4: ingress.yaml** (`if .Values.ingress.enabled`):
  - `ingressClassName`, host lấy từ values.
  - Path `/api` (Prefix) → `price-bot-api:8080`, path `/` (Prefix) → `price-bot-web:8080`.
  - Có block `tls` khi `ingress.tls.secretName` được đặt.
- [ ] **Step 5: monitoring.yaml**:
  - Thêm `"price-bot-api"` vào danh sách `values` của ServiceMonitor.
  - Thêm rule `ApiHighErrorRate`: `sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m])) > 0.05`, `for: 10m`, severity `warning`, summary tiếng Việt.
  - Sửa tên metric theo đúng output của instrumentator; tên thật kiểm tra ở Task 3, Step 4 qua `/metrics`.
- [ ] **Step 6: README gitops**:
  - Liệt kê template mới và các cờ `enabled`.
  - Thêm cách trỏ `pricebot.local` về IP node, NodePort của ingress-nginx.
- [ ] **Step 7: Kiểm tra** chạy `helm lint`, rồi `helm template` với `--set api.enabled=true,web.enabled=true,ingress.enabled=true,migrations.enabled=true` (qua docker như Task 7).
  - Expected: không lỗi.
  - Ingress có 2 path. Service api có cổng `http-metrics`. Deployment api/web có wave `1`.
- [ ] **Step 8: Commit** `feat: deploy api, web and ingress (feature-flagged)`

---

### Task 9: Triển khai lên cụm (cần chủ dự án thực hiện/đồng ý — có push)

Mỗi bước đều để hệ thống chạy được. Thứ tự tránh deploy image chưa tồn tại.

- [ ] **Step 1:** Push nhánh gitops và merge vào `main`; mọi cờ `enabled` đang `false`.
  - ArgoCD tạo `redis-queue` và thêm annotation sync-wave.
  - Kiểm tra `kubectl get pods -n price-bot`: `redis-queue-0` Running; bot và crawler vẫn chạy.
- [ ] **Step 2:** Push nhánh app và merge vào `main`.
  - CI chạy test, build 2 image, rồi `yq` cập nhật `.image.tag` và `.web.image.tag`.
  - Kiểm tra trên GHCR có `price-bot-web:<sha>`.
- [ ] **Step 3:** Trong gitops: `git pull --rebase origin main`, đặt `migrations.enabled: true`, push.
  - Kiểm tra `kubectl logs -n price-bot job/price-bot-migrate` có `Running upgrade  -> 0001`.
  - Kiểm tra `kubectl exec -n price-bot postgres-0 -- psql -U botuser -d pricebot -c "select * from alembic_version"` trả về `0001`.
  - Chạy `/now` trên bot: vẫn trả lời bình thường.
- [ ] **Step 4:** Đặt `api.enabled`, `web.enabled`, `ingress.enabled` thành `true`, push.
  - Thêm `pricebot.local` vào hosts của máy truy cập.
  - `curl http://pricebot.local:<nodeport>/api/market` trả JSON có giá.
  - Mở `/market` trên trình duyệt (cả điện thoại); F5 tại `/market` vẫn ra trang.
- [ ] **Step 5:** Prometheus targets có `serviceMonitor/price-bot/price-bot-metrics` với endpoint api `UP`.
- [ ] **Step 6:** Chạy lại diễn tập khôi phục backup (mục 5.2 báo cáo); DB khôi phục có thêm bảng `alembic_version`.
