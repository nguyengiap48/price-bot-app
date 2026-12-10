# Giai đoạn 2 (Sản phẩm) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Người dùng dán link Tiki / CellphoneS / FPT Shop / Thế Giới Di Động trên website, thấy giá hiện tại, giá niêm yết, min/max 30/90 ngày và biểu đồ lịch sử; giá được cào định kỳ qua hàng đợi Redis Streams, worker tự co giãn bằng KEDA.

**Architecture:** Adapter theo sàn (`app/shops/`) chuẩn hóa link và lấy `ProductSnapshot`; lớp dữ liệu (`app/products/`) giữ quy tắc lịch cào, ghi giá, trạng thái lỗi; `app.scheduler` (CronJob) chọn sản phẩm đến hạn và `XADD crawl:products`; `app.product_worker` (Deployment + KEDA) đọc stream theo consumer group, giới hạn tốc độ theo sàn bằng Redis `redis-queue`. API thêm `/api/products*`; web thêm trang chủ (dán link) và trang `/p/:id`.

**Tech Stack:** Python 3.12, asyncpg, redis.asyncio (Streams, Lua), httpx, BeautifulSoup/lxml, FastAPI, Alembic; React 19 + TanStack Query + Recharts; Helm, ArgoCD, KEDA `redis-streams` scaler, kube-prometheus-stack.

**Spec:** `docs/superpowers/specs/2026-12-09-product-price-tracker-design.md` (mục 6.1–6.3, 6.5, 6.7, 6.9–6.12; giai đoạn 2 ở 6.12).

## Global Constraints

- Không làm hỏng bot, `/track`, `/hunt`, `price_history` (spec mục 2). Migration chỉ **thêm** bảng/cột.
- Không thêm thư viện Python mới: dùng httpx, beautifulsoup4, lxml, redis đã có trong `requirements.txt`.
- Sàn đợt đầu: `tiki`, `cellphones`, `fptshop`, `tgdd` (đúng các mã này trong cột `products.shop`).
- "Một sản phẩm" = đúng biến thể/seller link trỏ tới; bỏ tham số tracking, **giữ** tham số biến thể (`spid` Tiki, `code` TGDĐ). `UNIQUE (shop, external_id, variant_id)`.
- "Giá" = giá bán công khai online, không coupon/thành viên/trả góp. TGDĐ cố định khu vực TP.HCM (`TGDD_PROVINCE_ID=1027`, cấu hình qua env).
- `product_prices` chỉ ghi khi giá hoặc tồn kho đổi, hoặc bản ghi trước đã ≥ 24h.
- Lịch cào: có watch đang bật → 2h (giai đoạn 3 mới có watch); có người xem trong 7 ngày → 24h; còn lại → dừng (`next_check_at = NULL`). Jitter ±10%.
- Lỗi liên tiếp ≥ 5 → `broken`; `NotFound` 2 lần liên tiếp → `unavailable`; cả hai thử lại mỗi 24h; thành công → `active`, `fail_count = 0`.
- Lịch sự với sàn: mặc định 1 request / 2 giây / sàn (`SHOP_MIN_INTERVAL_SECONDS=2`), User-Agent định danh (`SHOP_USER_AGENT`, mặc định `Mozilla/5.0 (compatible; PriceBot/1.0)`); `Blocked` → lùi theo cấp số nhân cho cả sàn (60s, 120s, … tối đa 3600s).
- Stream `crawl:products`, consumer group `product-workers`, message `{product_id, reason}` với `reason ∈ scheduled|new|manual`, `MAXLEN ~ 10000`.
- Metric: `product_crawl_total{shop,result}` (result ∈ ok|not_found|blocked|parse_error|transient), `product_crawl_duration_seconds{shop}`, `crawl_queue_lag`.
- Tài nguyên: limit mỗi pod Python ≤ 256Mi; KEDA `product_worker` min 0 / max 3; tổng requests thành phần mới ≤ ~1GB / 1 CPU.
- Chuỗi hiển thị tiếng Việt; tiền theo `formatVnd` hiện có (`95.000.000 đ`).
- Không đưa secret vào Git.

## Review Focus

1. `redis-queue` sập khi người dùng dán link → API vẫn tạo sản phẩm (201, `status=pending`, `next_check_at` = now để scheduler nhặt), giới hạn tốc độ theo IP "mở" (cho qua) thay vì 500. Test: Task 10 `test_add_product_when_queue_down`.
2. Worker không chạy (KEDA chưa cài/cờ tắt) → trang sản phẩm không polling vô hạn: dừng sau `MAX_PENDING_POLLS` lần và báo "Chưa lấy được giá". Test: Task 12 `poll.test.ts`.
3. Cùng sản phẩm, hai link khác nhau (tracking param, `www.`/`m.`, thứ tự query) → cùng một dòng `products`, chỉ một job. Test: Task 2–5 `test_parse_url_*`, Task 10 `test_add_same_product_twice_returns_same_id_and_enqueues_once`.
4. Worker chết giữa chừng → message được nhận lại bằng `XAUTOCLAIM` và xử lý lại; ghi giá idempotent. Test: Task 7 `test_claim_stale_takes_message_from_dead_consumer`, Task 9 `test_reprocessing_same_snapshot_does_not_duplicate_price`.
5. Sàn đổi giao diện (mất JSON-LD) → `ParseError`, worker không chết, `fail_count` tăng, đủ 5 lần → `broken`. Test: Task 3 `test_cellphones_without_jsonld_raises_parse_error`, Task 6 `test_five_failures_mark_broken`.

---

## File Structure

**price-bot-app**

| File | Trách nhiệm |
|---|---|
| `migrations/versions/0002_products.py` | bảng `products`, `product_prices` |
| `app/config.py` (sửa) | env mới: `REDIS_QUEUE_URL`, `ADMIN_CHAT_ID`, `SHOP_*`, `TGDD_PROVINCE_ID`, `PRODUCT_ADD_*` |
| `app/shops/base.py` | `ParsedUrl`, `ProductSnapshot`, lỗi phân loại, `ShopAdapter`, `normalize_list_price` |
| `app/shops/http.py` | `create_shop_client`, `get_or_raise` (map HTTP → lỗi) |
| `app/shops/jsonld.py` | trích JSON-LD từ HTML, đọc giá VND |
| `app/shops/tiki.py`, `cellphones.py`, `fptshop.py`, `tgdd.py` | adapter từng sàn |
| `app/shops/__init__.py` | `ADAPTERS`, `SHOP_CODES`, `get_adapter`, `parse_product_url`, `resolve_and_parse` |
| `app/products/schedule.py` | quy tắc `next_check_at` (thuần, không I/O) |
| `app/products/repo.py` | SQL: upsert, xem, thống kê, lịch sử, ghi thành công/lỗi, scheduler claim, admin reset |
| `app/queue/__init__.py` | `create_queue_client` |
| `app/queue/streams.py` | Redis Streams: group, enqueue, read, claim, ack, lag |
| `app/queue/ratelimit.py` | `DomainRateLimiter` (Lua), `allow_request` theo IP |
| `app/scheduler.py` | `python -m app.scheduler` |
| `app/product_worker.py` | `python -m app.product_worker` |
| `app/api/routes/products.py`, `app/api/products.py`, `app/api/schemas.py` (sửa), `app/api/main.py` (sửa), `app/api/deps.py` (sửa), `app/api/__main__.py` (sửa) | API sản phẩm |
| `app/main.py` (sửa) | lệnh `/admin_reset <shop>` |
| `tests/fixtures/shops/*` | trang thật đã lưu ngày 2026-12-10 |
| `web/src/lib/{api,poll,shops}.ts`, `web/src/pages/{HomePage,ProductPage}.tsx`, `web/src/components/{PriceChart,Layout}.tsx`, `web/src/App.tsx` | giao diện |

**price-bot-gitops**: `templates/_helpers.tpl` (sửa), `templates/scheduler-cronjob.yaml`, `templates/product-worker.yaml`, `templates/api.yaml` (sửa), `templates/monitoring.yaml` (sửa), `values.yaml` (sửa), `scripts/check_chart.py` (sửa), `README.md` (sửa).

## Fixtures (đã khảo sát 2026-12-10)

Lưu vào `tests/fixtures/shops/` (HTML nén gzip vì mỗi trang ~0.5–1.6MB):

| File | Nguồn | Giá trị kỳ vọng |
|---|---|---|
| `tiki_278628812.json` | `https://tiki.vn/api/v2/products/278628812?platform=web&spid=278630772` | title `Apple iPhone 17 Pro` (đã strip), price 30350000, list_price None (bằng price), in_stock True, image `https://salt.tikicdn.com/cache/280x280/ts/product/1d/5d/d1/3110f40a082220366ea047f174a2e837.jpg`, variant_label `Tiki Trading` |
| `cellphones_iphone-17-pro-max.html.gz` | `https://cellphones.com.vn/iphone-17-pro-max.html` | title `iPhone 17 Pro Max 256GB \| Chính hãng`, price 33990000 (JSON-LD là chuỗi `"33990000"`), list_price 39990000, in_stock True, image `https://cdn2.cellphones.com.vn/200x/media/catalog/product/i/p/iphone-17-pro-max_3.jpg` |
| `fptshop_iphone-17-pro.html.gz` | `https://fptshop.com.vn/dien-thoai/iphone-17-pro` | title `iPhone 17 Pro`, price 31990000, list_price 34990000, in_stock True, image `https://cdn2.fptshop.com.vn/unsafe/iphone_17_pro_deep_blue_1_4ba1759e35.png` |
| `tgdd_iphone-17-pro.html.gz` | `https://www.thegioididong.com/dtdd/iphone-17-pro` | không `code`: biến thể đầu `0131491004711` `iPhone 17 Pro 256GB Xanh Đậm` 31990000 InStock; `code=0131491004713` → `iPhone 17 Pro 256GB Cam Vũ Trụ` 31990000; `code=0131491004714` → `Bạc` OutOfStock; list_price (thẻ `<del>` đầu) 34990000; province 1027 |

Cách trích (đã xác nhận trên trang thật): Tiki = JSON API; CellphoneS/FPT = JSON-LD `@type: Product` (`offers.price`, `offers.availability`); TGDĐ = JSON-LD `@type: ProductGroup` → `hasVariant[]` (mỗi biến thể có `sku` = `code` trên URL, `offers`). Giá niêm yết: CellphoneS = `display_root_price` của bản ghi đầu tiên có `display_price` bằng giá JSON-LD (trong dữ liệu Next.js `self.__next_f`, chuỗi bị escape `\"display_root_price\":39990000,\"display_price\":33990000`); FPT = phần tử đầu tiên có class chứa `line-through`; TGDĐ = thẻ `<del>` đầu tiên. Cả 4 sàn trả 404 cho sản phẩm không tồn tại và trả 200 với UA `Mozilla/5.0 (compatible; PriceBot/1.0)`.

---

### Task 1: Migration 0002 và cấu hình

**Files:**
- Create: `migrations/versions/0002_products.py`
- Modify: `app/config.py`
- Test: `tests/test_migrations.py`

**Interfaces:**
- Produces: bảng `products(id BIGSERIAL PK, shop TEXT NOT NULL, external_id TEXT NOT NULL, variant_id TEXT NOT NULL DEFAULT '', variant_label TEXT, canonical_url TEXT NOT NULL, title TEXT, image_url TEXT, current_price BIGINT, list_price BIGINT, in_stock BOOLEAN, status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','active','unavailable','broken')), fail_count INT NOT NULL DEFAULT 0, last_error TEXT, last_checked_at TIMESTAMPTZ, next_check_at TIMESTAMPTZ, last_viewed_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), UNIQUE (shop, external_id, variant_id))`, index `ix_products_next_check_at (next_check_at)`; bảng `product_prices(id BIGSERIAL PK, product_id BIGINT NOT NULL REFERENCES products(id) ON DELETE CASCADE, price BIGINT NOT NULL, list_price BIGINT, in_stock BOOLEAN, recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW())`, index `ix_product_prices_product_recorded (product_id, recorded_at DESC)`.
- Produces: `settings.REDIS_QUEUE_URL` (mặc định `redis://redis-queue:6379/0`), `settings.ADMIN_CHAT_ID: int | None` (env rỗng → None), `settings.SHOP_MIN_INTERVAL_SECONDS: float = 2.0`, `settings.SHOP_USER_AGENT: str`, `settings.TGDD_PROVINCE_ID: int = 1027`, `settings.PRODUCT_ADD_LIMIT: int = 10`, `settings.PRODUCT_ADD_WINDOW_SECONDS: int = 300`.

- [ ] **Step 1: Write the failing tests** (thêm vào `tests/test_migrations.py`)

```python
async def test_0002_creates_products_tables(fresh_db_url):
    upgrade_to_head(fresh_db_url)
    conn = await asyncpg.connect(fresh_db_url)
    try:
        cols = {r["column_name"] for r in await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'products'")}
        assert {"shop", "external_id", "variant_id", "status", "fail_count", "last_error",
                "next_check_at", "last_viewed_at", "current_price", "list_price", "in_stock"} <= cols
        assert await conn.fetchval("SELECT version_num FROM alembic_version") == "0002"
        idx = {r["indexname"] for r in await conn.fetch("SELECT indexname FROM pg_indexes WHERE tablename IN ('products','product_prices')")}
        assert {"ix_products_next_check_at", "ix_product_prices_product_recorded"} <= idx
    finally:
        await conn.close()

async def test_products_unique_per_variant(fresh_db_url):
    upgrade_to_head(fresh_db_url)
    conn = await asyncpg.connect(fresh_db_url)
    try:
        sql = "INSERT INTO products (shop, external_id, variant_id, canonical_url) VALUES ('tiki','1',$1,'u')"
        await conn.execute(sql, "a")
        await conn.execute(sql, "b")
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(sql, "a")
    finally:
        await conn.close()
```

- [ ] **Step 2: Run** `pytest tests/test_migrations.py -v` — Expected: 2 test mới FAIL (bảng không tồn tại / version `0001`).
- [ ] **Step 3: Implement** `0002_products.py` (`revision="0002"`, `down_revision="0001"`, `upgrade` tạo đúng schema ở Interfaces bằng `op.execute` SQL thuần; `downgrade` xóa 2 bảng) và các thuộc tính `settings` ở Interfaces (đọc env bằng `os.getenv`, giữ kiểu như các trường hiện có).
- [ ] **Step 4: Run** `pytest tests/test_migrations.py -v` — Expected: PASS toàn bộ (kể cả test cũ chạy baseline trên DB có dữ liệu).
- [ ] **Step 5: Commit** `git commit -m "feat: add products and product_prices tables"`

---

### Task 2: Lõi adapter + Tiki

**Files:**
- Create: `app/shops/__init__.py`, `app/shops/base.py`, `app/shops/http.py`, `app/shops/tiki.py`, `tests/fixtures/shops/tiki_278628812.json`
- Test: `tests/test_shops_core.py`, `tests/test_shop_tiki.py`

**Interfaces:**
- Produces (`app/shops/base.py`):
  - `@dataclass(frozen=True) ParsedUrl(shop: str, external_id: str, variant_id: str, canonical_url: str)`
  - `@dataclass(frozen=True) ProductSnapshot(title: str, price: int, list_price: int | None, in_stock: bool, image_url: str | None, variant_label: str | None = None)`
  - Lỗi: `class ShopError(Exception)`; con `NotFound`, `Blocked`, `ParseError`, `Transient`; mỗi lớp có thuộc tính lớp `result: str` = `not_found` / `blocked` / `parse_error` / `transient`. `class UnsupportedUrl(ValueError)`.
  - `class ShopAdapter(ABC)`: `shop: str`, `hosts: frozenset[str]` (đã bỏ `www.`/`m.`), `def parse_url(self, url: str) -> ParsedUrl | None`, `async def fetch(self, client: httpx.AsyncClient, product: ParsedUrl) -> ProductSnapshot`.
  - `def normalize_list_price(price: int, list_price: int | None) -> int | None` — trả `list_price` chỉ khi `> price`, ngược lại `None`.
  - `def bare_host(url: str) -> str` — host chữ thường, bỏ tiền tố `www.` và `m.`.
- Produces (`app/shops/http.py`): `def create_shop_client(user_agent: str | None = None, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient` (timeout 15s, `follow_redirects=True`, header `User-Agent` = `settings.SHOP_USER_AGENT` nếu không truyền); `async def get_or_raise(client, url: str, **kw) -> httpx.Response` — 404/410 → `NotFound`, 403/429 → `Blocked`, 5xx hoặc `httpx.TimeoutException`/`httpx.TransportError` → `Transient`, mã khác ≠ 200 → `Transient`.
- Produces (`app/shops/__init__.py`): `ADAPTERS: list[ShopAdapter]`, `SHOP_CODES: frozenset[str]`, `def get_adapter(shop: str) -> ShopAdapter` (KeyError nếu không có), `def parse_product_url(url: str) -> ParsedUrl` (raise `UnsupportedUrl`), `SHORT_LINK_HOSTS = frozenset({"ti.ki"})`, `async def resolve_and_parse(url: str, client: httpx.AsyncClient) -> ParsedUrl` (host thuộc `SHORT_LINK_HOSTS` → GET theo redirect rồi parse `str(resp.url)`; còn lại gọi thẳng `parse_product_url`). Task 2 đăng ký `TikiAdapter`; Task 3–5 thêm adapter vào `ADAPTERS`.
- Tiki: `hosts={"tiki.vn"}`; path khớp `-p(\d+)\.html$` (cả `/product-p<ID>.html`); `variant_id` = query `spid` (chỉ chữ số) hoặc `''`; `canonical_url = https://tiki.vn/product-p<ID>.html` + `?spid=<spid>` nếu có; fetch `https://tiki.vn/api/v2/products/<ID>?platform=web` + `&spid=<spid>`; snapshot: `title=name.strip()`, `price=price`, `list_price=normalize_list_price(price, max(list_price, original_price))`, `in_stock = inventory_status == "available"`, `image_url=thumbnail_url`, `variant_label=current_seller.name`. JSON thiếu `price` hoặc không phải số → `ParseError`.

- [ ] **Step 1: Lưu fixture** — chép file JSON đã khảo sát (`scratchpad/recon/tiki_product.json`) thành `tests/fixtures/shops/tiki_278628812.json`; nếu mất file, tải lại bằng `curl -A "Mozilla/5.0 (compatible; PriceBot/1.0)" "<URL bảng Fixtures>"`.
- [ ] **Step 2: Write the failing tests**

```python
# tests/test_shops_core.py
@pytest.mark.parametrize("status,exc", [(404, NotFound), (410, NotFound), (403, Blocked), (429, Blocked), (503, Transient)])
async def test_get_or_raise_maps_status(status, exc):
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(status)))
    with pytest.raises(exc):
        await get_or_raise(client, "https://tiki.vn/x")

async def test_get_or_raise_maps_timeout_to_transient():
    def boom(request): raise httpx.ReadTimeout("slow", request=request)
    client = create_shop_client(transport=httpx.MockTransport(boom))
    with pytest.raises(Transient):
        await get_or_raise(client, "https://tiki.vn/x")

def test_normalize_list_price():
    assert normalize_list_price(100, 120) == 120
    assert normalize_list_price(100, 100) is None
    assert normalize_list_price(100, None) is None

def test_parse_product_url_rejects_unknown_shop():
    with pytest.raises(UnsupportedUrl):
        parse_product_url("https://shopee.vn/abc-i.1.2")
    with pytest.raises(UnsupportedUrl):
        parse_product_url("not a url")

async def test_resolve_short_link_follows_redirect():
    def handler(r):
        if r.url.host == "ti.ki":
            return httpx.Response(302, headers={"Location": "https://tiki.vn/apple-iphone-17-pro-p278628812.html?spid=278630772&utm_source=x"})
        return httpx.Response(200)
    client = create_shop_client(transport=httpx.MockTransport(handler))
    parsed = await resolve_and_parse("https://ti.ki/AbCd", client)
    assert (parsed.shop, parsed.external_id, parsed.variant_id) == ("tiki", "278628812", "278630772")

# tests/test_shop_tiki.py
def test_parse_url_tiki_drops_tracking_keeps_spid():
    a = parse_product_url("https://tiki.vn/apple-iphone-17-pro-p278628812.html?spid=278630772&utm_source=fb&itm_campaign=x")
    b = parse_product_url("https://www.tiki.vn/product-p278628812.html?itm_medium=y&spid=278630772")
    assert a == b == ParsedUrl("tiki", "278628812", "278630772", "https://tiki.vn/product-p278628812.html?spid=278630772")

def test_parse_url_tiki_without_spid():
    assert parse_product_url("https://tiki.vn/abc-p123.html").variant_id == ""

async def test_fetch_tiki_from_fixture():
    body = (FIXTURES / "tiki_278628812.json").read_bytes()
    seen = []
    def handler(r): seen.append(str(r.url)); return httpx.Response(200, content=body)
    snap = await get_adapter("tiki").fetch(create_shop_client(transport=httpx.MockTransport(handler)),
                                           parse_product_url("https://tiki.vn/p-p278628812.html?spid=278630772"))
    assert seen == ["https://tiki.vn/api/v2/products/278628812?platform=web&spid=278630772"]
    assert snap == ProductSnapshot("Apple iPhone 17 Pro", 30350000, None, True,
        "https://salt.tikicdn.com/cache/280x280/ts/product/1d/5d/d1/3110f40a082220366ea047f174a2e837.jpg", "Tiki Trading")

async def test_fetch_tiki_out_of_stock_and_list_price():
    data = json.loads((FIXTURES / "tiki_278628812.json").read_text(encoding="utf-8"))
    data.update(inventory_status="out_of_stock", list_price=35000000)
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=data)))
    snap = await get_adapter("tiki").fetch(client, parse_product_url("https://tiki.vn/p-p278628812.html"))
    assert (snap.in_stock, snap.list_price) == (False, 35000000)

async def test_fetch_tiki_missing_price_is_parse_error():
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"name": "x"})))
    with pytest.raises(ParseError):
        await get_adapter("tiki").fetch(client, parse_product_url("https://tiki.vn/p-p1.html"))
```
(`FIXTURES = Path(__file__).parent / "fixtures" / "shops"` khai báo đầu mỗi file test sàn.)

- [ ] **Step 3: Run** `pytest tests/test_shops_core.py tests/test_shop_tiki.py -v` — Expected: FAIL (`ModuleNotFoundError: app.shops`).
- [ ] **Step 4: Implement** các module ở Interfaces.
- [ ] **Step 5: Run** lại lệnh Step 3 — Expected: PASS.
- [ ] **Step 6: Commit** `git commit -m "feat: add shop adapter core and Tiki adapter"`

---

### Task 3: JSON-LD helper + CellphoneS

**Files:**
- Create: `app/shops/jsonld.py`, `app/shops/cellphones.py`, `tests/fixtures/shops/cellphones_iphone-17-pro-max.html.gz`
- Modify: `app/shops/__init__.py` (đăng ký)
- Test: `tests/test_shop_cellphones.py`

**Interfaces:**
- Produces (`jsonld.py`): `def extract_jsonld(html: str) -> list[dict]` (mọi khối `<script type="application/ld+json">`, bỏ qua khối JSON hỏng, làm phẳng list), `def find_by_type(items: list[dict], type_name: str) -> dict | None`, `def parse_vnd(value: object) -> int | None` (`33990000`, `"33990000"`, `"34.990.000đ"`, `"34.990.000 đ"` → int; rỗng/không có chữ số → None), `def is_in_stock(availability: str | None) -> bool` (đuôi `InStock` hoặc `LimitedAvailability` → True), `def first_image(image: object) -> str | None` (chuỗi, list chuỗi, hoặc list `ImageObject` có `url`).
- CellphoneS: `hosts={"cellphones.com.vn"}`; path đúng một đoạn `/<slug>.html` (slug `[a-z0-9-]+`), các path nhiều đoạn (vd `/mobile/apple.html`) → None; `external_id=slug`, `variant_id=''`, `canonical_url=https://cellphones.com.vn/<slug>.html`. Fetch canonical_url; JSON-LD `Product` thiếu hoặc không có `offers.price` → `ParseError`; `list_price` theo quy tắc ở mục Fixtures, qua `normalize_list_price`.

- [ ] **Step 1: Lưu fixture** — `gzip -c scratchpad/recon/cps_product.html > tests/fixtures/shops/cellphones_iphone-17-pro-max.html.gz`.
- [ ] **Step 2: Write the failing tests**

```python
def test_parse_vnd_variants():
    assert [parse_vnd(v) for v in (33990000, "33990000", "34.990.000đ", "34.990.000 đ", "", None)] == [33990000]*2 + [34990000]*2 + [None]*2

def test_parse_url_cellphones():
    a = parse_product_url("https://cellphones.com.vn/iphone-17-pro-max.html?utm_source=google&gclid=1")
    assert a == ParsedUrl("cellphones", "iphone-17-pro-max", "", "https://cellphones.com.vn/iphone-17-pro-max.html")
    with pytest.raises(UnsupportedUrl):
        parse_product_url("https://cellphones.com.vn/mobile/apple.html")

async def test_fetch_cellphones_from_fixture():
    html = gzip.decompress((FIXTURES / "cellphones_iphone-17-pro-max.html.gz").read_bytes())
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html)))
    snap = await get_adapter("cellphones").fetch(client, parse_product_url("https://cellphones.com.vn/iphone-17-pro-max.html"))
    assert snap == ProductSnapshot("iPhone 17 Pro Max 256GB | Chính hãng", 33990000, 39990000, True,
        "https://cdn2.cellphones.com.vn/200x/media/catalog/product/i/p/iphone-17-pro-max_3.jpg")

async def test_cellphones_without_jsonld_raises_parse_error():
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text="<html><body>đổi giao diện</body></html>")))
    with pytest.raises(ParseError):
        await get_adapter("cellphones").fetch(client, parse_product_url("https://cellphones.com.vn/x.html"))

async def test_cellphones_out_of_stock():
    html = ('<script type="application/ld+json">{"@type":"Product","name":"A","offers":{"price":"100",'
            '"availability":"https://schema.org/OutOfStock"}}</script>')
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=html)))
    snap = await get_adapter("cellphones").fetch(client, parse_product_url("https://cellphones.com.vn/a.html"))
    assert (snap.price, snap.in_stock, snap.list_price) == (100, False, None)
```

- [ ] **Step 3: Run** `pytest tests/test_shop_cellphones.py -v` — Expected: FAIL.
- [ ] **Step 4: Implement** `jsonld.py`, `cellphones.py`, đăng ký trong `ADAPTERS`.
- [ ] **Step 5: Run** lại — Expected: PASS.
- [ ] **Step 6: Commit** `git commit -m "feat: add CellphoneS adapter with JSON-LD parsing"`

---

### Task 4: FPT Shop

**Files:**
- Create: `app/shops/fptshop.py`, `tests/fixtures/shops/fptshop_iphone-17-pro.html.gz`
- Modify: `app/shops/__init__.py`
- Test: `tests/test_shop_fptshop.py`

**Interfaces:**
- Consumes: `jsonld.*`, `get_or_raise`, `normalize_list_price`.
- FPT: `hosts={"fptshop.com.vn"}`; path đúng hai đoạn `/<category>/<slug>`; `external_id="<category>/<slug>"`, `variant_id=''`, `canonical_url=https://fptshop.com.vn/<category>/<slug>`. JSON-LD `Product` → title/price/in_stock/image; `list_price` = số trong phần tử đầu tiên có class chứa `line-through` (BeautifulSoup + lxml), qua `normalize_list_price`.

- [ ] **Step 1: Lưu fixture** từ `scratchpad/recon/fpt_product.html` (gzip).
- [ ] **Step 2: Write the failing tests**

```python
def test_parse_url_fptshop():
    assert parse_product_url("https://fptshop.com.vn/dien-thoai/iphone-17-pro?utm_campaign=x") == \
        ParsedUrl("fptshop", "dien-thoai/iphone-17-pro", "", "https://fptshop.com.vn/dien-thoai/iphone-17-pro")
    with pytest.raises(UnsupportedUrl):
        parse_product_url("https://fptshop.com.vn/dien-thoai")

async def test_fetch_fptshop_from_fixture():
    html = gzip.decompress((FIXTURES / "fptshop_iphone-17-pro.html.gz").read_bytes())
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html)))
    snap = await get_adapter("fptshop").fetch(client, parse_product_url("https://fptshop.com.vn/dien-thoai/iphone-17-pro"))
    assert snap == ProductSnapshot("iPhone 17 Pro", 31990000, 34990000, True,
        "https://cdn2.fptshop.com.vn/unsafe/iphone_17_pro_deep_blue_1_4ba1759e35.png")

async def test_fptshop_404_is_not_found():
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    with pytest.raises(NotFound):
        await get_adapter("fptshop").fetch(client, parse_product_url("https://fptshop.com.vn/dien-thoai/khong-co"))
```

- [ ] **Step 3: Run** `pytest tests/test_shop_fptshop.py -v` — Expected: FAIL.
- [ ] **Step 4: Implement** `fptshop.py`, đăng ký.
- [ ] **Step 5: Run** — Expected: PASS.
- [ ] **Step 6: Commit** `git commit -m "feat: add FPT Shop adapter"`

---

### Task 5: Thế Giới Di Động

**Files:**
- Create: `app/shops/tgdd.py`, `tests/fixtures/shops/tgdd_iphone-17-pro.html.gz`
- Modify: `app/shops/__init__.py`
- Test: `tests/test_shop_tgdd.py`

**Interfaces:**
- TGDĐ: `hosts={"thegioididong.com"}`; path hai đoạn `/<category>/<slug>`; `variant_id` = query `code` (chỉ chữ số) hoặc `''`; `canonical_url=https://www.thegioididong.com/<category>/<slug>` + `?code=<code>` nếu có. Fetch canonical_url. Chọn biến thể trong `ProductGroup.hasVariant` có `offers`: khớp `sku == variant_id`; không có `code` → biến thể đầu tiên có `offers`; có `code` mà không khớp → `NotFound`. `title` = `name` biến thể, `variant_label` = `name` biến thể, `image_url` = `first_image(image)`, `list_price` = số trong thẻ `<del>` đầu tiên (qua `normalize_list_price`). Nếu trang có `province` (regex trên chuỗi đã/không escape: `province\\?"\s*:\s*\{\\?"id\\?"\s*:\s*(\d+)`) khác `settings.TGDD_PROVINCE_ID` → `ParseError("sai khu vực giá")`.

- [ ] **Step 1: Lưu fixture** từ `scratchpad/recon/tgdd_product.html` (gzip).
- [ ] **Step 2: Write the failing tests**

```python
def test_parse_url_tgdd_keeps_code():
    a = parse_product_url("https://m.thegioididong.com/dtdd/iphone-17-pro?code=0131491004713&utm_source=zalo")
    assert a == ParsedUrl("tgdd", "dtdd/iphone-17-pro", "0131491004713",
                          "https://www.thegioididong.com/dtdd/iphone-17-pro?code=0131491004713")

@pytest.mark.parametrize("url,title,in_stock", [
    ("https://www.thegioididong.com/dtdd/iphone-17-pro", "iPhone 17 Pro 256GB Xanh Đậm", True),
    ("https://www.thegioididong.com/dtdd/iphone-17-pro?code=0131491004713", "iPhone 17 Pro 256GB Cam Vũ Trụ", True),
    ("https://www.thegioididong.com/dtdd/iphone-17-pro?code=0131491004714", "iPhone 17 Pro 256GB Bạc", False),
])
async def test_fetch_tgdd_variants(url, title, in_stock):
    html = gzip.decompress((FIXTURES / "tgdd_iphone-17-pro.html.gz").read_bytes())
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html)))
    snap = await get_adapter("tgdd").fetch(client, parse_product_url(url))
    assert (snap.title, snap.price, snap.list_price, snap.in_stock, snap.variant_label) == (title, 31990000, 34990000, in_stock, title)

async def test_fetch_tgdd_unknown_code_is_not_found():
    html = gzip.decompress((FIXTURES / "tgdd_iphone-17-pro.html.gz").read_bytes())
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html)))
    with pytest.raises(NotFound):
        await get_adapter("tgdd").fetch(client, parse_product_url("https://www.thegioididong.com/dtdd/iphone-17-pro?code=999"))

async def test_fetch_tgdd_wrong_province_is_parse_error(monkeypatch):
    monkeypatch.setattr(settings, "TGDD_PROVINCE_ID", 1)
    html = gzip.decompress((FIXTURES / "tgdd_iphone-17-pro.html.gz").read_bytes())
    client = create_shop_client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=html)))
    with pytest.raises(ParseError):
        await get_adapter("tgdd").fetch(client, parse_product_url("https://www.thegioididong.com/dtdd/iphone-17-pro"))
```

- [ ] **Step 3: Run** `pytest tests/test_shop_tgdd.py -v` — Expected: FAIL.
- [ ] **Step 4: Implement** `tgdd.py`, đăng ký.
- [ ] **Step 5: Run** `pytest tests/test_shop_*.py tests/test_shops_core.py -v` — Expected: PASS.
- [ ] **Step 6: Commit** `git commit -m "feat: add Thegioididong adapter with variant and region handling"`

---

### Task 6: Lịch cào và lớp dữ liệu sản phẩm

**Files:**
- Create: `app/products/__init__.py`, `app/products/schedule.py`, `app/products/repo.py`
- Test: `tests/test_product_schedule.py`, `tests/test_product_repo.py`
- Modify: `tests/conftest.py` (fixture `db_pool`: pool asyncpg tới `fresh_db_url` đã `upgrade_to_head`)

**Interfaces:**
- Produces (`schedule.py`), hằng: `WATCHED_INTERVAL=2h`, `VIEWED_INTERVAL=24h`, `VIEW_WINDOW=7d`, `JITTER=0.10`, `RETRY_BROKEN=24h`, `FAIL_BASE=15min`, `BROKEN_AFTER=5`, `UNAVAILABLE_AFTER_NOT_FOUND=2`.
  - `def next_check_after_success(now: datetime, last_viewed_at: datetime | None, has_active_watch: bool = False, rng: Callable[[], float] = random.random) -> datetime | None` — chọn interval (watch → 2h; xem trong 7 ngày → 24h; còn lại → None), nhân hệ số `1 + (2*rng() - 1) * JITTER`.
  - `def next_check_after_failure(now: datetime, fail_count: int, status: str) -> datetime` — `broken`/`unavailable` → `now + 24h`; còn lại `now + FAIL_BASE * 2**(fail_count-1)`, tối đa 24h.
- Produces (`repo.py`), mọi hàm nhận `conn: asyncpg.Connection` (hoặc pool, ghi rõ) và `now` truyền vào:
  - `async def upsert_product(conn, parsed: ParsedUrl, now) -> tuple[asyncpg.Record, bool]` — sản phẩm mới: `status='pending'`, `next_check_at=now`, `last_viewed_at=now`; đã có: chỉ cập nhật `last_viewed_at=now`, `next_check_at=COALESCE(next_check_at, now)`; trả `(row, created)` (`xmax = 0`).
  - `async def get_product(conn, product_id: int) -> asyncpg.Record | None`
  - `async def mark_viewed(conn, product_id: int, now) -> None` — như nhánh "đã có" ở trên.
  - `async def product_stats(conn, product_id: int, now) -> dict[str, int | None]` — khóa `min_30d, max_30d, min_90d, max_90d` từ `product_prices`.
  - `async def product_history(conn, product_id: int, since: datetime | None) -> list[asyncpg.Record]` — cột `t` (=`recorded_at`), `price`, tăng dần theo thời gian.
  - `async def record_success(conn, product_id: int, snap: ProductSnapshot, now, next_check_at: datetime | None) -> bool` — cập nhật sản phẩm (`status='active'`, `fail_count=0`, `last_error=NULL`, tiêu đề/ảnh/giá/tồn kho/`variant_label`, `last_checked_at=now`, `next_check_at`); chèn `product_prices` nếu chưa có bản nào, hoặc `price`/`in_stock` khác bản cuối, hoặc bản cuối `recorded_at <= now - 24h`; trả có chèn hay không.
  - `async def record_failure(conn, product_id: int, result: str, now) -> str` — `fail_count+1`, `last_error=result`, `last_checked_at=now`; `not_found` và `last_error` trước đó cũng `not_found` → `unavailable`; ngược lại `fail_count >= 5` → `broken`; còn lại giữ status; `next_check_at = next_check_after_failure(...)`; trả status mới.
  - `async def defer_product(conn, product_id: int, until: datetime) -> None`
  - `async def claim_due_products(conn, now, limit: int = 200, lease: timedelta = timedelta(hours=1)) -> list[int]` — trong transaction: `SELECT id ... WHERE next_check_at <= now ORDER BY next_check_at LIMIT limit FOR UPDATE SKIP LOCKED`, rồi `next_check_at = now + lease` cho các id đó.
  - `async def reset_broken(conn, shop: str, now) -> int` — sản phẩm `broken` của shop: `fail_count=0`, `next_check_at=now`; trả số dòng.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_product_schedule.py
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
def test_failure_backoff():
    assert next_check_after_failure(NOW, 1, "active") == NOW + timedelta(minutes=15)
    assert next_check_after_failure(NOW, 3, "pending") == NOW + timedelta(minutes=60)
    assert next_check_after_failure(NOW, 20, "active") == NOW + timedelta(hours=24)
    assert next_check_after_failure(NOW, 5, "broken") == NOW + timedelta(hours=24)

# tests/test_product_repo.py (dùng db_pool; P = parse_product_url("https://tiki.vn/p-p1.html"))
async def test_upsert_creates_pending_then_reuses(db_pool): ...
    # lần 1: created True, status 'pending', next_check_at == NOW; lần 2 (NOW+1h): created False, cùng id
async def test_record_success_writes_price_only_on_change_or_daily(db_pool): ...
    # snap 100 lúc NOW → True; snap 100 lúc NOW+1h → False; snap 90 lúc NOW+2h → True;
    # snap 90 lúc NOW+26h → True (đã ≥24h); SELECT count(*) FROM product_prices == 3; status 'active'
async def test_five_failures_mark_broken(db_pool): ...
    # 4 lần record_failure('parse_error') → status 'pending'; lần 5 → 'broken', next_check_at == NOW+24h
async def test_repeated_not_found_marks_unavailable(db_pool): ...
    # 'not_found' → 'pending'; 'not_found' lần 2 → 'unavailable'
async def test_success_after_broken_resets(db_pool): ...
    # 5 lỗi → broken; record_success → 'active', fail_count 0, last_error NULL
async def test_claim_due_products_leases_and_skips_future(db_pool): ...
    # 2 sản phẩm: A next_check_at=NOW-1m, B=NOW+1h → claim == [A]; claim lần 2 cùng NOW == []
async def test_product_stats_windows(db_pool): ...
    # chèn giá 100 (NOW-40d), 90 (NOW-10d), 95 (NOW-1d) → {"min_30d": 90, "max_30d": 95, "min_90d": 90, "max_90d": 100}
async def test_reset_broken_only_targets_shop(db_pool): ...
    # 1 tiki broken, 1 tiki active, 1 cellphones broken → reset_broken('tiki') == 1; chỉ dòng tiki broken có next_check_at == NOW, fail_count 0
```
Mỗi `...` trên là các lệnh gọi + `assert` đúng như comment bên dưới (giá trị trong comment là assertion bắt buộc).

- [ ] **Step 2: Run** `pytest tests/test_product_schedule.py tests/test_product_repo.py -v` — Expected: FAIL (module chưa có).
- [ ] **Step 3: Implement** `schedule.py`, `repo.py`, fixture `db_pool`.
- [ ] **Step 4: Run** lại — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: add product repository and crawl scheduling rules"`

---

### Task 7: Hàng đợi và giới hạn tốc độ

**Files:**
- Create: `app/queue/__init__.py`, `app/queue/streams.py`, `app/queue/ratelimit.py`
- Test: `tests/test_queue_streams.py`, `tests/test_ratelimit.py`
- Modify: `tests/conftest.py` (fixture `queue` = `create_queue_client(redis_url, socket_timeout=10)` đã FLUSHDB, tự `aclose`)

**Interfaces:**
- `def create_queue_client(url: str | None = None, socket_timeout: float | None = 2.0) -> aioredis.Redis` — `decode_responses=True`, `socket_connect_timeout=2.0`, không ping.
- `streams.py`: `STREAM_CRAWL = "crawl:products"`, `GROUP = "product-workers"`, `STREAM_MAXLEN = 10000`; `async def ensure_group(r) -> None` (`XGROUP CREATE ... $ MKSTREAM`, bỏ qua `BUSYGROUP`); `async def enqueue_crawl(r, product_id: int, reason: Literal["scheduled","new","manual"]) -> str` (`XADD ... MAXLEN ~ 10000`, field `product_id`, `reason`); `async def read_batch(r, consumer: str, count: int = 1, block_ms: int = 5000) -> list[tuple[str, dict[str, str]]]`; `async def claim_stale(r, consumer: str, min_idle_ms: int, count: int = 10) -> list[tuple[str, dict[str, str]]]` (`XAUTOCLAIM`, bỏ entry đã bị xóa); `async def ack(r, message_id: str) -> None`; `async def queue_lag(r) -> int | None` (`lag` của `GROUP` trong `XINFO GROUPS`; không có group → None).
- `ratelimit.py`: `class DomainRateLimiter(redis, interval_seconds: float)` với `async def reserve(self, shop: str) -> float` (Lua nguyên tử, dùng `TIME` của Redis: khóa `ratelimit:next:<shop>` lưu thời điểm rảnh kế tiếp; trả số giây phải chờ, đã cộng thời gian còn lại của khóa chặn `ratelimit:block:<shop>`) và `async def penalize(self, shop: str) -> float` (`INCR ratelimit:blockcount:<shop>` TTL 6h; chặn `min(60 * 2**(n-1), 3600)` giây bằng `SET ratelimit:block:<shop> PX`; trả số giây); `async def allow_request(redis, key: str, limit: int, window_seconds: int) -> bool` (fixed window `INCR` + `EXPIRE` lần đầu).

- [ ] **Step 1: Write the failing tests**

```python
async def test_enqueue_read_ack(queue):
    await ensure_group(queue)
    await enqueue_crawl(queue, 42, "new")
    [(mid, fields)] = await read_batch(queue, "w1", block_ms=100)
    assert fields == {"product_id": "42", "reason": "new"}
    await ack(queue, mid)
    assert (await queue.xpending(STREAM_CRAWL, GROUP))["pending"] == 0

async def test_claim_stale_takes_message_from_dead_consumer(queue):
    await ensure_group(queue); await enqueue_crawl(queue, 7, "scheduled")
    await read_batch(queue, "dead", block_ms=100)          # nhận nhưng không ack
    claimed = await claim_stale(queue, "alive", min_idle_ms=0)
    assert [f["product_id"] for _, f in claimed] == ["7"]

async def test_queue_lag_counts_undelivered(queue):
    assert await queue_lag(queue) is None
    await ensure_group(queue)
    for i in range(3): await enqueue_crawl(queue, i, "scheduled")
    assert await queue_lag(queue) == 3
    await read_batch(queue, "w", count=1, block_ms=100)
    assert await queue_lag(queue) == 2

async def test_ensure_group_is_idempotent(queue):
    await ensure_group(queue); await ensure_group(queue)

async def test_reserve_spaces_requests_per_shop(queue):
    lim = DomainRateLimiter(queue, 2.0)
    assert await lim.reserve("tiki") == 0
    assert 1.9 <= await lim.reserve("tiki") <= 2.0
    assert await lim.reserve("tgdd") == 0

async def test_penalize_backs_off_exponentially(queue):
    lim = DomainRateLimiter(queue, 2.0)
    assert await lim.penalize("fptshop") == 60
    assert await lim.reserve("fptshop") >= 59
    assert await lim.penalize("fptshop") == 120

async def test_allow_request_fixed_window(queue):
    assert [await allow_request(queue, "k", 3, 60) for _ in range(4)] == [True, True, True, False]
```

- [ ] **Step 2: Run** `pytest tests/test_queue_streams.py tests/test_ratelimit.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** theo Interfaces.
- [ ] **Step 4: Run** lại — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: add Redis Streams queue helpers and per-shop rate limiter"`

---

### Task 8: Scheduler

**Files:**
- Create: `app/scheduler.py`
- Modify: `app/metrics.py` (thêm `push_scheduler_metrics`)
- Test: `tests/test_scheduler.py`

**Interfaces:**
- Consumes: `claim_due_products`, `ensure_group`, `enqueue_crawl`, `queue_lag`.
- Produces: `async def run_scheduler(pool, queue, now: datetime, limit: int = 200) -> int` (trả số job đã đẩy); `async def push_scheduler_metrics(enqueued: int, lag: int | None) -> None` (Pushgateway job `price_bot_scheduler`, registry riêng, gauge `product_scheduler_enqueued`, `product_scheduler_last_run_timestamp_seconds`, `crawl_queue_lag` — bỏ gauge lag khi `None`; lỗi đẩy chỉ ghi warning như `push_crawler_metrics`); `async def main() -> None` (tạo pool/queue, `run_scheduler(now=datetime.now(timezone.utc))`, đẩy metric, đóng kết nối). `python -m app.scheduler` chạy `main`.

- [ ] **Step 1: Write the failing test**

```python
async def test_scheduler_enqueues_due_products_once(db_pool, queue):
    # tạo 2 sản phẩm qua upsert_product lúc NOW-1m (đến hạn) và 1 sản phẩm next_check_at = NOW+1h
    assert await run_scheduler(db_pool, queue, NOW) == 2
    assert await queue_lag(queue) == 2
    assert await run_scheduler(db_pool, queue, NOW) == 0      # đã dời next_check_at (lease)
    entries = await queue.xrange(STREAM_CRAWL)
    assert {e[1]["reason"] for e in entries} == {"scheduled"}
```

- [ ] **Step 2: Run** `pytest tests/test_scheduler.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `run_scheduler` (claim trong transaction, commit, rồi `ensure_group` + `enqueue_crawl` từng id), `push_scheduler_metrics`, `main`.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: add product scheduler CronJob entrypoint"`

---

### Task 9: Product worker

**Files:**
- Create: `app/product_worker.py`
- Modify: `app/metrics.py` (thêm `PRODUCT_CRAWL_TOTAL`, `PRODUCT_CRAWL_DURATION` trên registry mặc định)
- Test: `tests/test_product_worker.py`

**Interfaces:**
- Consumes: Task 2–7.
- Produces:
  - `MAX_RATE_WAIT_SECONDS = 30.0`, `STALE_MESSAGE_MS = 600_000`.
  - `@dataclass WorkerContext(pool, queue, client: httpx.AsyncClient, limiter: DomainRateLimiter, now: Callable[[], datetime], sleep: Callable[[float], Awaitable[None]] = asyncio.sleep)`
  - `async def process_product(ctx, product_id: int) -> str` — trả `ok|not_found|blocked|parse_error|transient|deferred|skipped`: không có sản phẩm → `skipped`; `wait = limiter.reserve(shop)`; `wait > 30` → `defer_product(now + wait)` → `deferred`; ngược lại `sleep(wait)`; `adapter.fetch` (đo `PRODUCT_CRAWL_DURATION{shop}`); thành công → `record_success(..., next_check_after_success(now, last_viewed_at))`; `Blocked` → `secs = limiter.penalize(shop)`, `defer_product(now + secs)`; `NotFound`/`ParseError`/`Transient` → `record_failure(result)`; exception bất ngờ từ adapter → log + `record_failure("parse_error")`. Tăng `PRODUCT_CRAWL_TOTAL{shop,result}` cho 5 kết quả crawl (không đếm `deferred`/`skipped`). Lỗi DB nổi lên (không bắt).
  - `async def handle_message(ctx, message_id: str, fields: dict[str, str]) -> None` — `product_id` không phải số → log + ack; còn lại `process_product` rồi `ack` (không ack nếu `process_product` raise).
  - `async def run_loop(ctx, consumer: str, stop: asyncio.Event) -> None` — `ensure_group`; lặp đến khi `stop`: `claim_stale(min_idle=STALE_MESSAGE_MS)` hoặc `read_batch(count=1, block_ms=5000)`, gọi `handle_message`.
  - `async def main() -> None` — `start_metrics_server(8000)`, consumer = env `HOSTNAME`, queue `socket_timeout=10`, SIGTERM/SIGINT đặt `stop`.

- [ ] **Step 1: Write the failing tests** (ctx với `MockTransport` trả fixture Tiki, `sleep` ghi lại thời gian, `now=lambda: NOW`)

```python
async def test_process_success_records_price(db_pool, queue, tiki_ctx, tiki_product_id):
    assert await process_product(tiki_ctx, tiki_product_id) == "ok"
    row = await get_product(db_pool, tiki_product_id)
    assert (row["status"], row["current_price"], row["title"]) == ("active", 30350000, "Apple iPhone 17 Pro")
    assert row["next_check_at"] is not None

async def test_reprocessing_same_snapshot_does_not_duplicate_price(db_pool, tiki_ctx, tiki_product_id):
    await process_product(tiki_ctx, tiki_product_id); await process_product(tiki_ctx, tiki_product_id)
    assert await db_pool.fetchval("SELECT count(*) FROM product_prices") == 1

async def test_blocked_penalizes_shop_and_defers(db_pool, blocked_ctx, tiki_product_id):   # transport trả 429
    assert await process_product(blocked_ctx, tiki_product_id) == "blocked"
    row = await get_product(db_pool, tiki_product_id)
    assert row["fail_count"] == 0 and row["next_check_at"] == NOW + timedelta(seconds=60)

async def test_long_rate_wait_defers_without_fetching(db_pool, queue, tiki_ctx, tiki_product_id):
    await DomainRateLimiter(queue, 2.0).penalize("tiki")         # chặn 60s
    assert await process_product(tiki_ctx, tiki_product_id) == "deferred"
    assert tiki_ctx.client_calls == 0

async def test_unexpected_adapter_error_counts_as_parse_error(db_pool, broken_ctx, tiki_product_id):  # transport trả JSON rác
    assert await process_product(broken_ctx, tiki_product_id) == "parse_error"
    assert (await get_product(db_pool, tiki_product_id))["fail_count"] == 1

async def test_handle_message_acks_bad_payload(queue, tiki_ctx):
    await ensure_group(queue); await queue.xadd(STREAM_CRAWL, {"product_id": "abc"})
    [(mid, f)] = await read_batch(queue, "w", block_ms=100)
    await handle_message(tiki_ctx, mid, f)
    assert (await queue.xpending(STREAM_CRAWL, GROUP))["pending"] == 0

async def test_crawl_metric_incremented(tiki_ctx, tiki_product_id):
    before = REGISTRY.get_sample_value("product_crawl_total", {"shop": "tiki", "result": "ok"}) or 0
    await process_product(tiki_ctx, tiki_product_id)
    assert REGISTRY.get_sample_value("product_crawl_total", {"shop": "tiki", "result": "ok"}) == before + 1
```
(Fixture `tiki_ctx`/`blocked_ctx`/`broken_ctx` khai báo trong file test; `tiki_product_id` tạo bằng `upsert_product` với link Tiki của bảng Fixtures; `client_calls` đếm số request mà `MockTransport` nhận.)

- [ ] **Step 2: Run** `pytest tests/test_product_worker.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** theo Interfaces.
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: add product worker consuming crawl stream"`

---

### Task 10: API sản phẩm

**Files:**
- Create: `app/api/routes/products.py`, `app/api/products.py`
- Modify: `app/api/schemas.py`, `app/api/main.py`, `app/api/deps.py`, `app/api/__main__.py`, `tests/conftest.py` (`app_obj` truyền `queue_url=redis_url`), `openapi.json`
- Test: `tests/test_products_api.py`

**Interfaces:**
- `create_app(database_url=None, redis_url=None, queue_url=None)` — lifespan thêm `state.queue = create_queue_client(queue_url or settings.REDIS_QUEUE_URL)` và `state.http = create_shop_client()` (đóng khi tắt); `deps.get_queue`, `deps.get_http`.
- `app/api/__main__.py`: `uvicorn.run(..., proxy_headers=True, forwarded_allow_ips="*")` (pod chỉ nhận traffic qua ingress trong cụm; cần để `request.client.host` là IP thật cho giới hạn tốc độ).
- Schemas: `ProductRangeKey = Literal["7d","30d","90d","all"]`; `AddProductRequest(url: str = Field(min_length=1, max_length=2048))`; `ProductOut(id: int, shop: str, url: str, title: str | None, image_url: str | None, current_price: int | None, list_price: int | None, in_stock: bool | None, status: Literal["pending","active","unavailable","broken"], variant_label: str | None, last_checked_at: datetime | None)`; `ProductStats(min_30d, max_30d, min_90d, max_90d: int | None)`; `ProductDetail(ProductOut)` thêm `stats: ProductStats`; `ProductPricePoint(t: datetime, price: int)`; `ProductHistoryResponse(product_id: int, range: ProductRangeKey, points: list[ProductPricePoint])`.
- Routes (`prefix="/api/products"`):
  - `POST ""` → giới hạn `allow_request(queue, f"ratelimit:add:{ip}", settings.PRODUCT_ADD_LIMIT, settings.PRODUCT_ADD_WINDOW_SECONDS)` (Redis lỗi → cho qua, log warning); vượt → 429 `"Bạn thêm sản phẩm quá nhanh, vui lòng thử lại sau ít phút."`; `resolve_and_parse` → `UnsupportedUrl` → 422 `"Link chưa được hỗ trợ. Hiện hỗ trợ: Tiki, CellphoneS, FPT Shop, Thế Giới Di Động."`; `upsert_product`; mới tạo → `ensure_group` + `enqueue_crawl(id, "new")` (Redis lỗi → log, vẫn trả 201); trả `ProductOut`, 201 nếu mới, 200 nếu đã có.
  - `GET "/{product_id}"` → 404 `"Không tìm thấy sản phẩm"` hoặc `mark_viewed` + `ProductDetail`.
  - `GET "/{product_id}/history?range=30d"` (mặc định `30d`; `7d`/`30d`/`90d` lùi 7/30/90 ngày, `all` không giới hạn) → 404 nếu không có sản phẩm.

- [ ] **Step 1: Write the failing tests**

```python
TIKI = "https://tiki.vn/apple-iphone-17-pro-p278628812.html?spid=278630772&utm_source=fb"

async def test_add_product_creates_pending_and_enqueues(api_client, app_obj):
    r = await api_client.post("/api/products", json={"url": TIKI})
    assert r.status_code == 201
    body = r.json()
    assert (body["shop"], body["status"], body["url"]) == ("tiki", "pending", "https://tiki.vn/product-p278628812.html?spid=278630772")
    [(_, fields)] = await app_obj.state.queue.xrange(STREAM_CRAWL)
    assert fields == {"product_id": str(body["id"]), "reason": "new"}

async def test_add_same_product_twice_returns_same_id_and_enqueues_once(api_client, app_obj):
    a = (await api_client.post("/api/products", json={"url": TIKI})).json()
    r = await api_client.post("/api/products", json={"url": "https://www.tiki.vn/product-p278628812.html?itm=1&spid=278630772"})
    assert r.status_code == 200 and r.json()["id"] == a["id"]
    assert await app_obj.state.queue.xlen(STREAM_CRAWL) == 1

async def test_add_unsupported_url(api_client):
    r = await api_client.post("/api/products", json={"url": "https://shopee.vn/x-i.1.2"})
    assert r.status_code == 422 and r.json()["detail"].startswith("Link chưa được hỗ trợ")

async def test_add_product_rate_limited(api_client, monkeypatch):
    monkeypatch.setattr(settings, "PRODUCT_ADD_LIMIT", 2)
    codes = [(await api_client.post("/api/products", json={"url": TIKI})).status_code for _ in range(3)]
    assert codes == [201, 200, 429]

async def test_add_product_when_queue_down(fresh_db_url, redis_url):
    upgrade_to_head(fresh_db_url)
    app = create_app(fresh_db_url, redis_url, queue_url="redis://127.0.0.1:1/0")
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/api/products", json={"url": TIKI})
        assert r.status_code == 201
        row = await app.state.pool.fetchrow("SELECT status, next_check_at FROM products")
        assert row["status"] == "pending" and row["next_check_at"] is not None

async def test_get_product_detail_stats_and_marks_viewed(api_client, app_obj): ...
    # tạo bằng POST, chèn product_prices 100 (NOW-40d), 90 (NOW-10d), 95 (NOW-1d), đặt last_viewed_at = NOW-30d
    # GET → 200, stats == {"min_30d": 90, "max_30d": 95, "min_90d": 90, "max_90d": 100}; last_viewed_at trong DB ≥ thời điểm trước GET
async def test_get_missing_product_404(api_client):
    assert (await api_client.get("/api/products/999")).status_code == 404
async def test_history_ranges(api_client, app_obj): ...
    # cùng dữ liệu trên: range=30d → 2 điểm [90, 95] tăng dần theo t; range=all → 3 điểm; range=1d → 422
```

- [ ] **Step 2: Run** `pytest tests/test_products_api.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** theo Interfaces.
- [ ] **Step 4: Run** `pytest -q` — Expected: toàn bộ PASS (test cũ vẫn xanh).
- [ ] **Step 5: Regenerate** `python scripts/export_openapi.py` — Expected: `openapi.json` có `/api/products`, `/api/products/{product_id}`, `/api/products/{product_id}/history`.
- [ ] **Step 6: Commit** `git commit -m "feat: add products API with per-IP rate limit"`

---

### Task 11: Lệnh bot `/admin_reset`

**Files:**
- Modify: `app/main.py`
- Test: `tests/test_admin_reset.py`

**Interfaces:**
- Consumes: `reset_broken`, `SHOP_CODES`, `settings.ADMIN_CHAT_ID`.
- Produces: `async def admin_reset_reply(pool, sender_id: int | None, text: str, now: datetime) -> str | None` trong `app/main.py` (hàm thuần để test; handler aiogram chỉ gọi nó và `answer` nếu khác None): người gửi ≠ `ADMIN_CHAT_ID` (hoặc `ADMIN_CHAT_ID` None) → `None` (im lặng); sai cú pháp/shop lạ → `"Cú pháp: /admin_reset <tiki|cellphones|fptshop|tgdd>"`; đúng → `"Đã đặt lại {n} sản phẩm lỗi của {shop}. Scheduler sẽ cào lại trong vòng 5 phút."`.

- [ ] **Step 1: Write the failing tests**

```python
async def test_admin_reset_ignores_non_admin(db_pool, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_CHAT_ID", 1)
    assert await admin_reset_reply(db_pool, 2, "/admin_reset tiki", NOW) is None

async def test_admin_reset_rejects_unknown_shop(db_pool, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_CHAT_ID", 1)
    assert (await admin_reset_reply(db_pool, 1, "/admin_reset shopee", NOW)).startswith("Cú pháp")

async def test_admin_reset_resets_broken(db_pool, monkeypatch):
    monkeypatch.setattr(settings, "ADMIN_CHAT_ID", 1)
    # 1 sản phẩm tiki broken
    assert await admin_reset_reply(db_pool, 1, "/admin_reset tiki", NOW) == \
        "Đã đặt lại 1 sản phẩm lỗi của tiki. Scheduler sẽ cào lại trong vòng 5 phút."
```

- [ ] **Step 2: Run** `pytest tests/test_admin_reset.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `admin_reset_reply` và handler `@dp.message(Command("admin_reset"))` (không thêm vào `/help` công khai).
- [ ] **Step 4: Run** — Expected: PASS.
- [ ] **Step 5: Commit** `git commit -m "feat: add /admin_reset bot command for broken products"`

---

### Task 12: Web — trang chủ dán link và trang sản phẩm

**Files:**
- Create: `web/src/lib/poll.ts`, `web/src/lib/shops.ts`, `web/src/pages/HomePage.tsx`, `web/src/pages/ProductPage.tsx`
- Modify: `web/src/lib/api.ts`, `web/src/lib/api-types.ts` (`npm run gen:api`), `web/src/components/PriceChart.tsx`, `web/src/components/Layout.tsx`, `web/src/App.tsx`
- Test: `web/src/lib/poll.test.ts`, `web/src/pages/HomePage.test.tsx`, `web/src/pages/ProductPage.test.tsx`

**Interfaces:**
- `api.ts`: type `ProductOut`, `ProductDetail`, `ProductHistoryResponse`, `ProductRangeKey` từ `api-types`; `class ApiError extends Error { status: number }` (message = `detail` nếu là chuỗi, ngược lại `"Có lỗi xảy ra, vui lòng thử lại."`); `addProduct(url: string): Promise<ProductOut>` (POST JSON); `fetchProduct(id: number): Promise<ProductDetail>`; `fetchProductHistory(id: number, range: ProductRangeKey): Promise<ProductHistoryResponse>`. `getJson` hiện có ném `ApiError`.
- `poll.ts`: `export const MAX_PENDING_POLLS = 40`, `export const PENDING_POLL_MS = 3000`, `export function nextPollDelay(status: string | undefined, polls: number): number | false` (chỉ `pending` và `polls < MAX_PENDING_POLLS` → 3000).
- `shops.ts`: `SHOP_NAMES: Record<string, string>` = `{ tiki: 'Tiki', cellphones: 'CellphoneS', fptshop: 'FPT Shop', tgdd: 'Thế Giới Di Động' }`.
- `PriceChart`: props đổi thành `points: { t: string; buy: number; sell: number }[]` (MarketPage giữ nguyên cách gọi; ProductPage truyền `{t, buy: price, sell: price}` nên chỉ vẽ một đường).
- Routes: `/` → `HomePage` (bỏ redirect sang `/market`), `/p/:id` → `ProductPage`, `/market` giữ nguyên. Layout nav: `Trang chủ` (`/`, `end`), `Thị trường`.
- HomePage: tiêu đề `Theo dõi giá sản phẩm`, input placeholder `Dán link sản phẩm Tiki, CellphoneS, FPT Shop, Thế Giới Di Động…`, nút `Xem giá` (disabled khi rỗng hoặc đang gửi); thành công → `navigate('/p/' + id)`; lỗi → hiện `error.message`.
- ProductPage: `useQuery(['product', id], refetchInterval: q => nextPollDelay(q.state.data?.status, q.state.dataUpdateCount))`. Hiển thị: ảnh, tiêu đề, tên sàn (`SHOP_NAMES`), `variant_label`, giá `formatVnd(current_price)`, giá niêm yết gạch ngang nếu có, `Còn hàng`/`Hết hàng`, link `Xem trên {tên sàn}` tới `url`, 4 ô `Thấp nhất 30 ngày`/`Cao nhất 30 ngày`/`Thấp nhất 90 ngày`/`Cao nhất 90 ngày` (null → `—`), tab `7N`/`30N`/`90N`/`Tất cả` cho biểu đồ (mặc định `30N`). Trạng thái: `pending` → `Đang lấy giá…` (hết lượt poll → `Chưa lấy được giá. Hệ thống sẽ tự thử lại, bạn quay lại sau ít phút.`); `broken` → `Sàn đang thay đổi giao diện, giá có thể chưa cập nhật.`; `unavailable` → `Sản phẩm không còn bán trên sàn.`; lỗi 404 → `Không tìm thấy sản phẩm`.

- [ ] **Step 1: Write the failing tests**

```ts
// poll.test.ts
expect(nextPollDelay('pending', 0)).toBe(3000)
expect(nextPollDelay('pending', MAX_PENDING_POLLS)).toBe(false)
expect(nextPollDelay('active', 0)).toBe(false)
expect(nextPollDelay(undefined, 0)).toBe(false)

// HomePage.test.tsx (MemoryRouter + Routes có route '/p/:id' render "trang sản phẩm {id}")
it('dán link rồi chuyển tới trang sản phẩm', ...)    // fetch POST trả {id: 7,...} → findByText('trang sản phẩm 7'); body gửi đi == {"url": "<link>"}
it('hiện lỗi API trả về', ...)                        // 422 {detail: 'Link chưa được hỗ trợ. ...'} → findByText(/Link chưa được hỗ trợ/)
it('nút Xem giá bị khóa khi chưa nhập', ...)

// ProductPage.test.tsx (route '/p/:id', mock fetch theo URL; mock ResponsiveContainer như MarketPage.test)
it('hiện giá, giá niêm yết và thống kê', ...)        // current 31990000, list 34990000, stats min_30d 30000000 → '31.990.000 đ', '34.990.000 đ', '30.000.000 đ', 'FPT Shop'
it('hiện đang lấy giá khi pending', ...)              // → 'Đang lấy giá…'
it('báo sàn lỗi khi broken', ...)                     // → 'Sàn đang thay đổi giao diện, giá có thể chưa cập nhật.'
it('báo không tìm thấy khi 404', ...)                 // → 'Không tìm thấy sản phẩm'
```
Mỗi `...` là thân test với các assertion ghi ở comment cùng dòng.

- [ ] **Step 2: Run** `cd web && npm test` — Expected: FAIL (module chưa có).
- [ ] **Step 3: Implement** (chạy `npm run gen:api` sau khi Task 10 đã cập nhật `openapi.json`).
- [ ] **Step 4: Run** `npm run lint && npm test && npm run build` — Expected: lint sạch, test PASS, build thành công.
- [ ] **Step 5: Commit** `git commit -m "feat(web): add home link box and product page"`

---

### Task 13: Chart gitops — scheduler, worker, KEDA, cảnh báo

**Repo:** `price-bot-gitops`, nhánh `feat/phase2-products` tách từ `origin/main` mới nhất.

**Files:**
- Modify: `charts/price-bot/templates/_helpers.tpl`, `templates/api.yaml`, `templates/monitoring.yaml`, `values.yaml`, `scripts/check_chart.py`, `README.md`
- Create: `charts/price-bot/templates/scheduler-cronjob.yaml`, `charts/price-bot/templates/product-worker.yaml`

**Interfaces:**
- `_helpers.tpl`: `define "price-bot.queueEnv"` → danh sách env `REDIS_QUEUE_URL` (`redis://redis-queue:6379/0`), `SHOP_MIN_INTERVAL_SECONDS` (`.Values.shops.minIntervalSeconds | quote`), `SHOP_USER_AGENT` (`.Values.shops.userAgent | quote`), `TGDD_PROVINCE_ID` (`.Values.shops.tgddProvinceId | quote`). `api.yaml` thêm `{{- include "price-bot.queueEnv" . | nindent 12 }}` dưới `env:`.
- `values.yaml` thêm: `shops: {minIntervalSeconds: 2, userAgent: "Mozilla/5.0 (compatible; PriceBot/1.0)", tgddProvinceId: 1027}`; `scheduler: {enabled: false, schedule: "*/5 * * * *", resources: {requests: {cpu: 20m, memory: 64Mi}, limits: {cpu: 200m, memory: 128Mi}}}`; `productWorker: {enabled: false, keda: {enabled: false, minReplicas: 0, maxReplicas: 3, lagCount: 5}, resources: {requests: {cpu: 50m, memory: 96Mi}, limits: {cpu: 300m, memory: 256Mi}}}`.
- `scheduler-cronjob.yaml` (khi `scheduler.enabled`): CronJob `price-bot-scheduler`, wave `"1"`, `concurrencyPolicy: Forbid`, `activeDeadlineSeconds: 120`, lệnh `["python","-m","app.scheduler"]`, `envFrom` secret + `queueEnv`.
- `product-worker.yaml` (khi `productWorker.enabled`): Service `price-bot-product-worker` (port `http-metrics` 8000, label `app: price-bot-product-worker`); Deployment cùng tên, wave `"1"`, lệnh `["python","-m","app.product_worker"]`, `terminationGracePeriodSeconds: 30`, **chỉ** đặt `replicas: 1` khi `keda.enabled` false (để KEDA quản replicas, ArgoCD không giành lại); khi `keda.enabled`: ScaledObject `price-bot-product-worker` (wave `"2"`), `minReplicaCount`/`maxReplicaCount` từ values, `cooldownPeriod: 300`, trigger `redis-streams` với `address: redis-queue.{{ .Release.Namespace }}.svc.cluster.local:6379`, `stream: crawl:products`, `consumerGroup: product-workers`, `lagCount` (chuỗi), `activationLagCount: "0"`.
- `monitoring.yaml`: ServiceMonitor thêm `"price-bot-product-worker"`; 3 alert mới: `ProductShopFailing` (`(sum by (shop) (rate(product_crawl_total{result="ok"}[30m])) / sum by (shop) (rate(product_crawl_total[30m]))) < 0.5 and sum by (shop) (increase(product_crawl_total[30m])) >= 3`, for 5m, warning, summary có `{{ `{{ $labels.shop }}` }}`), `CrawlQueueLagGrowing` (`min_over_time(crawl_queue_lag[30m]) > 0 and delta(crawl_queue_lag[30m]) > 0`, for 5m, warning), `ProductSchedulerStopped` (`time() - product_scheduler_last_run_timestamp_seconds > 1800`, for 5m, critical).
- `README.md`: mục "Cài KEDA (một lần cho cả cụm)" với các lệnh ở Task 14 bước 1 và giải thích cờ `productWorker.keda.enabled`.

- [ ] **Step 1: Write the failing checks** trong `scripts/check_chart.py`: render với `scheduler.enabled=true, productWorker.enabled=true` → CronJob `price-bot-scheduler` wave `1`, lệnh `app.scheduler`; Deployment `price-bot-product-worker` có `replicas == 1`, không có ScaledObject; render thêm `productWorker.keda.enabled=true` → Deployment **không** có khóa `replicas`, ScaledObject có `minReplicaCount 0`, `maxReplicaCount 3`, trigger `type == "redis-streams"`, `metadata.stream == "crawl:products"`, `metadata.consumerGroup == "product-workers"`; env `REDIS_QUEUE_URL` có trong api, scheduler, worker; ServiceMonitor chứa `price-bot-product-worker`; PrometheusRule có 3 alert mới; mặc định (cờ tắt) không render scheduler/worker.
- [ ] **Step 2: Run** `python scripts/check_chart.py` — Expected: các dòng `FAIL:` mới.
- [ ] **Step 3: Implement** templates, values, README.
- [ ] **Step 4: Run** `python scripts/check_chart.py` — Expected: `OK`; thêm kubeconform (`-ignore-missing-schemas`, CRD catalog) trên bản render bật mọi cờ — Expected: `Invalid: 0, Errors: 0`.
- [ ] **Step 5: Commit** `git commit -m "feat: deploy product scheduler, worker and KEDA scaler (feature-flagged)"`

---

### Task 14: Triển khai lên cụm (người dùng làm, có hướng dẫn đầy đủ)

Chạy theo thứ tự; mỗi bước có lệnh, kết quả đúng, và cách xử lý khi sai. Nội dung chi tiết đưa vào tin nhắn cuối cho người dùng (ghi nhớ feedback: mọi bước phải có lệnh cụ thể).

1. **[VM] Cài KEDA:** `helm repo add kedacore https://kedacore.github.io/charts && helm repo update`; `helm search repo kedacore/keda` (lấy số ở cột `CHART VERSION`); `helm install keda kedacore/keda --namespace keda --create-namespace --version <VERSION>`; kiểm tra `kubectl -n keda get pods` (tất cả `Running`) và `kubectl get crd scaledobjects.keda.sh`.
2. **Merge PR app** → CI xanh, repo gitops có commit `chore: update images to <sha>`.
3. **Merge PR gitops** (cờ mới vẫn tắt) → Job migrate chạy `0001 -> 0002`: `kubectl -n price-bot logs job/price-bot-migrate` có `Running upgrade 0001 -> 0002`; `psql ... -c "\dt products*"` thấy 2 bảng.
4. **[Windows] Bật** `scheduler.enabled`, `productWorker.enabled`, `productWorker.keda.enabled` trong `values.yaml`, push → `kubectl -n price-bot get cronjob price-bot-scheduler`, `kubectl -n price-bot get scaledobject` (`READY True`).
5. **Thử thật:** dán một link Tiki trên web → `kubectl -n price-bot get pods -l app=price-bot-product-worker -w` thấy pod được tạo; trang sản phẩm có giá trong ~1 phút; sau 5 phút không có job mới, pod worker co về 0.
6. **Prometheus:** target `price-bot-product-worker` `up` khi có pod; `crawl_queue_lag` có trên Pushgateway.
7. **Diễn tập khôi phục:** như quy trình hiện có, thêm `select count(*) from products` và `alembic_version = 0002` trên DB khôi phục.
