# Giai đoạn 5a: Theo dõi giá Shopee qua máy đọc — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Shopee thành sàn thứ 5: người dùng dán link Shopee (web hoặc `/watch`), một máy đọc (Chrome thật + extension) đọc "Giá Sau Voucher" theo lịch, server lưu lịch sử và báo Telegram như 4 sàn kia.

**Architecture:** Sản phẩm Shopee nằm chung bảng `products` nhưng được đánh dấu `agent_only`: scheduler/worker bỏ qua. Máy đọc kéo việc qua `/api/agent/*` (heartbeat, claim, result). Kết quả được map thành `ProductSnapshot` rồi đi qua `record_crawl_success` / `record_crawl_failure` có sẵn. Extension MV3 mở trang trong một tab riêng và **quan sát chỉ-đọc** response `get_pc` mà trang tự tải.

**Tech Stack:** Python 3.12, FastAPI, asyncpg, Alembic, redis Streams (notify), pytest-asyncio; extension: TypeScript, esbuild, Vitest, Chrome MV3; Helm.

**Spec:** `docs/superpowers/specs/2026-12-17-shopee-agent-design.md`

## Global Constraints
- Cấm lách chống bot: không giả fingerprint/header, không tự gọi API Shopee, không sửa request của trang, không giải captcha, không Playwright/Puppeteer/CDP cho Shopee. Extension chỉ điều hướng tab và đọc response trang tự tải.
- Đơn vị tiền trong JSON Shopee ×100.000. Giá lưu DB là đồng (int).
- Giá chính của Shopee = giá sau voucher (`product_price.price`). `pre_voucher_price` = `item.price`. `list_price` = `item.price_before_discount` (qua `normalize_list_price`).
- Mặc định: `SHOPEE_DAILY_PAGE_BUDGET=400`, `SHOPEE_MIN_PAGE_GAP_SECONDS=20`, `SHOPEE_WATCH_INTERVAL=3h` (giây: 10800), phần watch = 80% ngân sách, ngưỡng quá tải = interval ≥ 12 giờ, `SHOPEE_WATCH_LIMIT=5` mỗi người.
- `AGENT_TOKEN` trống → mọi `/api/agent/*` trả 404. So token bằng `hmac.compare_digest`.
- `needs_login`/`captcha` không bao giờ tính lỗi cho sản phẩm. Máy đọc offline không làm sản phẩm thành `broken`/`unavailable`.
- Payload result ≤ 256 KB (413 nếu vượt).
- Ngày "hôm nay" của ngân sách tính theo giờ Việt Nam (UTC+7).
- Mọi chỗ hiển thị giá Shopee ghi "Giá sau voucher (voucher công khai)".
- Secret không vào Git. Commit kết thúc bằng `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Lệnh test Python: `.superpowers/sdd/pt.sh <args>` (Postgres 55432, Redis 56379 trong Docker). Web: `cd web && npm test`. Extension: `cd extension && npm test`.

## Review Focus
1. Hai lần claim gần như cùng lúc (extension retry do timeout mạng) → không giao cùng sản phẩm hai lần, và không vượt nhịp tối thiểu. Test ở Task 6: `test_claim_respects_min_gap_and_lease`.
2. Result nộp lại hai lần với cùng `job_id` (extension retry) → lần sau không ghi trùng giá và không báo trùng. Test ở Task 6: `test_result_replay_is_idempotent`.
3. `get_pc` có `single_value = -1` (sản phẩm nhiều phân loại, giá dạng khoảng) hoặc `has_final_price = false` → vẫn ra giá hợp lý (range_min / item.price_min), không ra số âm. Test ở Task 9: `maps range price` và `falls back to item price when no final price`.
4. Trang tải `get_pc` của **sản phẩm khác** (gợi ý, "sản phẩm tương tự") trước `get_pc` của job → extension không được lấy nhầm. Test ở Task 9: `ignores get_pc of a different item`.
5. Token sai hoặc thiếu → 401, không lộ là tính năng có bật. Token trống ở server → 404 kể cả khi client gửi token. Test ở Task 6: `test_agent_auth`.

---

### Task 1: Thu fixture `get_pc` thật (cần chủ dự án có mặt)

**Files:**
- Create: `tests/fixtures/shopee/get_pc_voucher.json`, `tests/fixtures/shopee/get_pc_range.json`, `tests/fixtures/shopee/README.md`
- (Task 9 sẽ copy sang `extension/test/fixtures/`)

**Interfaces:**
- Produces: các file JSON dạng `{"error": null, "data": {"item": {...}, "product_price": {...}}}`, chỉ giữ các trường dưới đây.

- [ ] **Step 1: Báo chủ dự án** mở Chrome (đã đăng nhập tài khoản Shopee phụ, Claude in Chrome kết nối). Không có chủ dự án thì dừng task này và chuyển sang Task 2. Các task 2–8 không cần fixture, Task 9 cần.
- [ ] **Step 2: Với 2 sản phẩm** (1 món có voucher shop, `has_final_price: true`; 1 món nhiều phân loại có giá khác nhau): mở `https://shopee.vn/product/<shopid>/<itemid>` trong tab mới của Claude in Chrome. Chờ tải xong rồi ghi lại 3 điều: URL cuối, trang có gọi `/api/v4/pdp/get_pc` không (`performance.getEntriesByType('resource')`), và tham số `item_id`/`shop_id` của request đó.
- [ ] **Step 3: Lấy body `get_pc` mà trang đã tải** bằng `fetch` của chính trang tới đúng URL trong performance entries (cách đã dùng ở thử nghiệm). **Không** dùng iframe hay `fetch` gốc để tránh mã của trang. Rút gọn còn:
  - `error`
  - `data.item`: `item_id`, `shop_id`, `title`, `image`, `price`, `price_min`, `price_max`, `price_before_discount`, `stock`, `normal_stock`, `item_status`, `status`, `is_sold_out` nếu có, và `models[].{model_id,name,price,price_before_discount,stock,normal_stock}`
  - `data.product_price`: `price`, `price_before_discount`, `has_final_price`, `discount`, `final_price_info.{model_id,hint_text,final_price_vouchers}`

  **Bỏ** `data.account` cùng mọi trường về người dùng.
- [ ] **Step 4: Chuyển JSON ra file.** Nếu công cụ chặn output vì chuỗi số dài: đổi số thành chuỗi có tiền tố rồi khôi phục khi ghi file, hoặc xin chủ dự án cho tải xuống bằng Blob (hỏi trước, nêu tên file). Ghi `tests/fixtures/shopee/*.json` và `README.md` (ngày thu, URL dạng `product/<shopid>/<itemid>`, trường tồn kho nào phản ánh hết hàng).
- [ ] **Step 5: Kiểm tra**

Run: `.venv/Scripts/python -c "import json;d=json.load(open('tests/fixtures/shopee/get_pc_voucher.json',encoding='utf-8'))['data'];print(d['item']['price'], d['product_price']['price'], 'account' in d)"`
Expected: 2 số nguyên lớn (×100.000), số thứ hai ≤ số thứ nhất, `False`.

- [ ] **Step 6: Commit** `test: fixture get_pc Shopee thật (đã rút gọn, bỏ thông tin tài khoản)`. Đóng các tab đã mở.

### Task 2: Adapter Shopee (nhận diện link)

**Files:**
- Create: `app/shops/shopee.py`, `tests/test_shop_shopee.py`
- Modify: `app/shops/base.py` (thêm `agent_only: bool = False` vào `ShopAdapter`), `app/shops/__init__.py` (đăng ký, `AGENT_SHOPS`, `is_agent_shop`), `app/alerts/messages.py` (`SHOP_NAMES["shopee"] = "Shopee"`), `web/src/lib/shops.ts`

**Interfaces:**
- Produces:
  - `ShopeeAdapter(shop="shopee", agent_only=True)`.
  - `AGENT_SHOPS: frozenset[str]` (= `{"shopee"}`) và `is_agent_shop(shop: str) -> bool`.
  - `SHORT_LINK_HOSTS` thêm `"s.shopee.vn"`.
  - `ShortLinkUnresolved(UnsupportedUrl)`, ném khi mở link rút gọn lỗi hoặc ra trang không phải sản phẩm.
  - `SHORT_LINK_MSG = "Không mở được link rút gọn. Hãy mở link trong trình duyệt rồi gửi link đầy đủ của sản phẩm."`, dùng ở API (422) và trong reply `/watch`.

- [ ] **Step 1: Viết test**
```python
@pytest.mark.parametrize("url", [
    "https://shopee.vn/Tai-nghe-bluetooth-X87-i.1541796848.52157713787",
    "https://shopee.vn/Tai-nghe-bluetooth-X87-i.1541796848.52157713787?sp_atk=abc&xptdk=1",
    "https://shopee.vn/product/1541796848/52157713787",
    "https://www.shopee.vn/product/1541796848/52157713787/",
])
def test_parse_shopee_urls(url):
    p = parse_product_url(url)
    assert (p.shop, p.external_id, p.variant_id) == ("shopee", "1541796848.52157713787", "")
    assert p.canonical_url == "https://shopee.vn/product/1541796848/52157713787"

@pytest.mark.parametrize("url", ["https://shopee.vn/", "https://shopee.vn/flash_sale",
                                 "https://shopee.vn/search?keyword=x", "https://shopee.vn/shop/123"])
def test_non_product_shopee_urls_rejected(url):
    with pytest.raises(UnsupportedUrl):
        parse_product_url(url)

def test_shopee_is_agent_only():
    assert is_agent_shop("shopee") and not is_agent_shop("tiki")
    assert get_adapter("shopee").agent_only is True

async def test_fetch_is_never_called():
    with pytest.raises(NotImplementedError):
        await get_adapter("shopee").fetch(None, parse_product_url("https://shopee.vn/product/1/2"))

async def test_short_link_blocked_gives_specific_error():
    transport = httpx.MockTransport(lambda req: httpx.Response(403, json={"error": 90309999}))
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
        with pytest.raises(ShortLinkUnresolved):
            await resolve_and_parse("https://s.shopee.vn/AbC123", client)
```
  Thêm vào `tests/test_products_api.py` test: link `s.shopee.vn` không giải được → 422, detail = `SHORT_LINK_MSG`.
- [ ] **Step 2: Chạy** `.superpowers/sdd/pt.sh tests/test_shop_shopee.py -v`. Expected: FAIL (ImportError/UnsupportedUrl).
- [ ] **Step 3: Cài** `ShopeeAdapter.parse_url`. Regex trên path: `-i\.(\d+)\.(\d+)$` hoặc `^/product/(\d+)/(\d+)/?$`. `fetch` ném `NotImplementedError("Shopee chỉ được đọc bởi máy đọc")`. Web `SHOP_NAMES.shopee = 'Shopee'`.
- [ ] **Step 4: Chạy lại test file**, rồi chạy `tests/test_shops_core.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: adapter Shopee (chỉ nhận diện link, agent_only)`.

### Task 3: Sản phẩm Shopee không đi qua hàng đợi cào

**Files:**
- Modify: `app/products/repo.py` (`claim_due_products`), `app/api/routes/products.py` (`add_product`), `app/bot/watch_commands.py` (`watch_reply`), `app/product_worker.py` (`process_product`)
- Test: `tests/test_product_repo.py`, `tests/test_products_api.py`, `tests/test_bot_watch_commands.py`, `tests/test_product_worker.py`

**Interfaces:**
- Consumes: `is_agent_shop`, `AGENT_SHOPS` (Task 2).
- Produces: `claim_due_products(conn, now, limit=200, lease=CLAIM_LEASE)` không bao giờ trả id của shop trong `AGENT_SHOPS`.

- [ ] **Step 1: Viết test**
  - `test_claim_due_skips_agent_shops`: một sản phẩm tiki và một shopee, cả hai `next_check_at = now - 1m`. `claim_due_products` chỉ trả id tiki, và `next_check_at` của shopee giữ nguyên.
  - `test_add_shopee_product_not_enqueued`: POST `/api/products` với link Shopee → 201, `XLEN crawl:products == 0`, `next_check_at` của dòng ≤ now.
  - `test_watch_shopee_not_enqueued`: `/watch https://shopee.vn/product/1/2 500k` → reply chứa "Đang theo dõi" và stream rỗng.
  - `test_worker_skips_agent_shop`: `process_product` với sản phẩm shopee trả `"skipped"`, không gọi adapter.
- [ ] **Step 2: Chạy 4 test.** Expected: FAIL (shopee bị claim hoặc XADD; worker gọi `fetch` → `parse_error`).
- [ ] **Step 3: Cài**
  - `claim_due_products`: thêm `AND shop <> ALL($3::text[])` với `list(AGENT_SHOPS)`.
  - `add_product` và `watch_reply`: `if created and not is_agent_shop(parsed.shop)` mới enqueue. Sản phẩm Shopee giữ `next_check_at = now` sẵn có từ `upsert_product`.
  - `process_product`: sau `get_adapter`, `if adapter.agent_only: return "skipped"`.
- [ ] **Step 4: Chạy 4 file test liên quan.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: sản phẩm Shopee không vào hàng đợi cào`.

### Task 4: Migration 0004 và giá trước voucher

**Files:**
- Create: `migrations/versions/0004_shopee_agent.py`
- Modify: `app/shops/base.py` (`ProductSnapshot`), `app/products/repo.py` (`record_success_locked`), `app/api/schemas.py` (`ProductOut`), `app/api/products.py` (`to_product_out`), `openapi.json`, `web/src/api-types.ts`
- Test: `tests/test_migrations.py`, `tests/test_product_repo.py`, `tests/test_products_api.py`

**Interfaces:**
- Produces:
  - `ProductSnapshot.pre_voucher_price: int | None = None`, `ProductSnapshot.voucher_info: dict | None = None`.
  - Cột `products.pre_voucher_price BIGINT`, `products.voucher_info JSONB`, `product_prices.pre_voucher_price BIGINT`.
  - Bảng `agent_heartbeats(id SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1), last_seen_at TIMESTAMPTZ, status TEXT NOT NULL DEFAULT 'unknown', version TEXT, detail TEXT, pages_day DATE, pages_today INT NOT NULL DEFAULT 0, last_claim_at TIMESTAMPTZ)`, có seed 1 dòng.
  - `ProductOut.pre_voucher_price: int | None`, `ProductOut.voucher_info: dict | None`.

- [ ] **Step 1: Viết test**
  - `test_migration_0004_up_down`: theo khuôn test migration hiện có. Lên head thì cột và bảng tồn tại, `SELECT count(*) FROM agent_heartbeats` = 1. Xuống 0003 thì cột và bảng mất.
  - `test_record_success_stores_pre_voucher`: snapshot `price=139000, pre_voucher_price=144000, voucher_info={"shop_voucher": {"code": "NV9S3432", "discount": 5000}, "platform_voucher": None}`. Sau đó `products.pre_voucher_price == 144000`, `voucher_info["shop_voucher"]["code"] == "NV9S3432"`, `product_prices` có dòng mới với `pre_voucher_price == 144000`.
  - Sửa test chi tiết sản phẩm: response có `pre_voucher_price` và `voucher_info` (null với tiki).
- [ ] **Step 2: Chạy.** Expected: FAIL.
- [ ] **Step 3: Cài.** Migration chỉ thêm (downgrade xóa đúng những gì đã thêm). `record_success_locked` ghi 2 cột products. `voucher_info` lưu bằng `json.dumps`, đọc ra dict qua codec jsonb (dùng codec có sẵn của pool nếu có, nếu không thì `json.loads` trong `to_product_out`). INSERT `product_prices` thêm `pre_voucher_price`.

  **Điều kiện "giá đổi" giữ nguyên** (chỉ so `price` và `in_stock`).
- [ ] **Step 4: Chạy** `.superpowers/sdd/pt.sh -q`, rồi `.venv/Scripts/python scripts/export_openapi.py` và `cd web && npm run gen:api`. Expected: toàn suite PASS; `git diff openapi.json` chỉ có 2 trường mới.
- [ ] **Step 5: Commit** `feat: migration 0004 — giá trước voucher, voucher_info, agent_heartbeats`.

### Task 5: Lịch và ngân sách Shopee

**Files:**
- Create: `app/shopee/__init__.py`, `app/shopee/budget.py`, `tests/test_shopee_budget.py`
- Modify: `app/config.py`, `app/products/schedule.py` (`next_check_after_success` nhận `watched_interval`), `app/alerts/service.py` (`record_crawl_success` dùng interval Shopee), `app/watches/repo.py` (thêm `count_watched_products(conn, shop) -> int`)

**Interfaces:**
- Produces:
  - `settings.SHOPEE_DAILY_PAGE_BUDGET=400`, `SHOPEE_MIN_PAGE_GAP_SECONDS=20`, `SHOPEE_WATCH_INTERVAL_SECONDS=10800`, `SHOPEE_WATCH_LIMIT=5`, `AGENT_TOKEN: str = ""`.
  - `WATCH_SHARE = 0.8`, `OVERLOAD_INTERVAL = timedelta(hours=12)`.
  - `shopee_watch_interval(watched_products: int, budget: int, base: timedelta) -> timedelta` = `max(base, 24h × n / (WATCH_SHARE × budget))`.
  - `is_overloaded(interval: timedelta) -> bool` (≥ 12h).
  - `vn_today(now: datetime) -> date`.
  - `next_check_after_success(now, last_viewed_at, has_active_watch=False, rng=..., watched_interval=WATCHED_INTERVAL)`.

- [ ] **Step 1: Viết test**
```python
def test_interval_floor():
    assert shopee_watch_interval(0, 400, timedelta(hours=3)) == timedelta(hours=3)
    assert shopee_watch_interval(40, 400, timedelta(hours=3)) == timedelta(hours=3)

def test_interval_stretches():
    assert shopee_watch_interval(80, 400, timedelta(hours=3)) == timedelta(hours=6)
    assert is_overloaded(shopee_watch_interval(160, 400, timedelta(hours=3)))
    assert not is_overloaded(shopee_watch_interval(159, 400, timedelta(hours=3)))

def test_vn_today_rolls_at_17_utc():
    assert vn_today(datetime(2026, 12, 17, 16, 59, tzinfo=timezone.utc)) == date(2026, 12, 17)
    assert vn_today(datetime(2026, 12, 17, 17, 0, tzinfo=timezone.utc)) == date(2026, 12, 18)
```
  Thêm vào `tests/test_alert_service.py` test `test_shopee_success_uses_shopee_interval`: sản phẩm shopee có 1 watch, `rng=lambda: 0.5`. Sau `record_crawl_success`, `next_check_at - now == 3h`. Sản phẩm tiki tương tự vẫn `== 2h`.
- [ ] **Step 2: Chạy.** Expected: FAIL.
- [ ] **Step 3: Cài.** `count_watched_products` đếm `DISTINCT w.product_id` có watch đang bật và `p.shop = $1`. Trong `record_crawl_success`: nếu `is_agent_shop(product["shop"])` thì tính `watched_interval` bằng `shopee_watch_interval(count, ...)`, gọi trong cùng connection.
- [ ] **Step 4: Chạy** `.superpowers/sdd/pt.sh tests/test_shopee_budget.py tests/test_alert_service.py tests/test_product_schedule.py -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: lịch và ngân sách trang cho Shopee`.

### Task 6: API máy đọc

**Files:**
- Create: `app/api/routes/agent.py`, `app/shopee/agent.py` (nghiệp vụ: heartbeat, claim, apply result, job id), `tests/test_agent_api.py`
- Modify: `app/api/main.py` (include router), `app/api/schemas.py`, `openapi.json`

**Interfaces:**
- Consumes: Task 2–5.
- Produces:
  - Route `POST /api/agent/heartbeat`. Body `AgentHeartbeat{version: str (≤40), status: Literal["ok","needs_login","captcha","paused"], detail: str | None (≤500)}` → `AgentConfig{min_page_gap_seconds: int, pages_left_today: int}`.
  - Route `POST /api/agent/jobs/claim` → `AgentClaim{job: AgentJob | None}`, với `AgentJob{id: str, kind: Literal["product"], url: str, product_id: int, item_id: str}` (`item_id` = phần sau dấu chấm của `external_id`).
  - Route `POST /api/agent/jobs/result`. Body `AgentResult{job_id: str, ok: bool, data: AgentProductData | None, error: Literal["not_found","parse_error","needs_login","captcha"] | None}` → `{"status": "applied"|"ignored"}`.
  - `AgentProductData{title: str (1..300), price: int (1..10^11), pre_voucher_price: int | None, list_price: int | None, in_stock: bool, image_url: str | None (https://), voucher_info: dict | None}`.
  - `make_job_id(kind, product_id, claimed_at, secret) -> str` và `parse_job_id(job_id, secret) -> tuple[str, int, datetime]`. Định dạng `product.<id>.<unix>.<hmac16>`. Sai chữ ký → 422.

- [ ] **Step 1: Viết test** (`monkeypatch.setattr(settings, "AGENT_TOKEN", "t0k")` trừ test 404)
  - `test_agent_auth`: token trống ở server → 404 cả 3 route kể cả khi gửi `Bearer x`. Token bật: thiếu header → 401, sai → 401, đúng → 200.
  - `test_heartbeat_updates_row_and_notifies_admin_once`: `ADMIN_CHAT_ID=99`. Gửi `ok` rồi `captcha` rồi `captcha`. `XLEN notify:telegram == 1`, tin chứa "captcha" và hướng dẫn "bấm Tiếp tục trong extension". Gửi tiếp `ok` rồi `needs_login` → stream có 2 tin.
  - `test_claim_returns_watched_shopee_first`: 3 sản phẩm shopee đến hạn (A có watch, B chỉ xem, C có watch với `next_check_at` muộn hơn A) và 1 tiki đến hạn. Lần claim đầu trả A, `url == canonical_url`, `item_id` đúng. `next_check_at` của A bị đẩy thêm 1 giờ.
  - `test_claim_respects_min_gap_and_lease`: claim → job. Claim ngay lần nữa → `job: null` (chưa đủ 20 giây). Giả lập `last_claim_at = now - 21s` → claim trả sản phẩm **khác** A.
  - `test_claim_refuses_when_budget_spent_or_not_ok`: `pages_today = 400` (hôm nay giờ VN) → null. `status = 'captcha'` → null. `pages_day` là hôm qua → đếm lại từ 0 và claim được.
  - `test_result_ok_records_price_and_alerts`: watch `target=140000`, product `current_price=150000`. Nộp ok với `price=139000, pre_voucher_price=144000` → `current_price == 139000`, `notify:telegram` có tin, `pages_today` tăng 1.
  - `test_result_replay_is_idempotent`: nộp cùng job_id 2 lần → lần 2 trả `ignored`, `product_prices` chỉ thêm 1 dòng, chỉ 1 tin. Cách nhận biết: `last_checked_at >= claimed_at` của job thì bỏ qua.
  - `test_result_captcha_does_not_penalize`: nộp `captcha` → `fail_count` không đổi, `next_check_at <= now`, heartbeat `status == 'captcha'`, admin được báo (cùng luật chỉ một lần).
  - `test_result_not_found_uses_failure_path`: `fail_count` tăng 1, `last_error == 'not_found'`.
  - `test_result_payload_limits`: body > 256 KB → 413. `price = 0` → 422. Job id bị sửa chữ ký → 422.
- [ ] **Step 2: Chạy.** Expected: FAIL (404 vì route chưa có).
- [ ] **Step 3: Cài.**
  - Auth: một dependency đọc `Authorization`.
  - `claim` chạy trong 1 transaction:
    1. Khóa `agent_heartbeats FOR UPDATE`.
    2. Kiểm tra `status == 'ok'`, gap, và ngân sách (reset `pages_today` khi `pages_day != vn_today`).
    3. `SELECT ... FROM products WHERE shop = ANY(AGENT_SHOPS) AND next_check_at <= now ORDER BY (EXISTS watch active) DESC, next_check_at LIMIT 1 FOR UPDATE SKIP LOCKED`.
    4. Đặt `next_check_at = now + CLAIM_LEASE` và `last_claim_at = now`.
  - `result` ok: dựng `ProductSnapshot(title, price, normalize_list_price(price, list_price), in_stock, image_url, None, pre_voucher_price, voucher_info)` rồi gọi `record_crawl_success`.
  - `not_found`/`parse_error` → `record_crawl_failure`.
  - `needs_login`/`captcha` → `defer_product(now)` và cập nhật heartbeat theo cùng luật báo admin.
  - Mọi result (kể cả lỗi) tăng `pages_today` và `PRODUCT_CRAWL_TOTAL.labels(shop="shopee", result=<ok|not_found|parse_error|blocked>)` (`captcha`/`needs_login` tính là `blocked`).
  - Tin admin gửi qua `enqueue_notification(queue, Notification(ADMIN_CHAT_ID, text, "agent", 0))`. Không có `ADMIN_CHAT_ID` thì chỉ log warning.
  - Giới hạn 256 KB: kiểm `Content-Length` (và độ dài body thực) trong route trước khi parse.
- [ ] **Step 4: Chạy** `.superpowers/sdd/pt.sh tests/test_agent_api.py -v`, rồi toàn suite, rồi export OpenAPI. Expected: PASS, `openapi.json` có 3 route mới.
- [ ] **Step 5: Commit** `feat: API máy đọc (heartbeat, claim, result)`.

### Task 7: Giới hạn watch Shopee

**Files:**
- Modify: `app/watches/service.py` (`create_watch`, `reactivate_allowed`), `app/api/routes/watches.py`, `app/bot/watch_commands.py`
- Test: `tests/test_watches_service.py`, `tests/test_watches_api.py`, `tests/test_bot_watch_commands.py`

**Interfaces:**
- Consumes: `count_watched_products`, `shopee_watch_interval`, `is_overloaded` (Task 5); `is_agent_shop` (Task 2).
- Produces:
  - `ShopeeWatchLimitReached(limit)` và `ShopeeOverloaded`, cả hai kế thừa `WatchLimitReached`, để route cũ vẫn trả 409.
  - Chữ: `SHOPEE_LIMIT_MSG = "Mỗi người chỉ được theo dõi tối đa {n} sản phẩm Shopee cùng lúc."`, `SHOPEE_OVERLOADED_MSG = "Shopee đang quá tải, tạm thời chưa nhận theo dõi mới. Bạn thử lại sau nhé."`.
  - `reactivate_allowed(conn, chat_id, product_id, limit) -> bool` giữ chữ ký, nhưng ném 2 lỗi trên cho sản phẩm Shopee.

- [ ] **Step 1: Viết test**
  - Service: người dùng có 5 watch Shopee đang bật → watch Shopee thứ 6 ném `ShopeeWatchLimitReached`. Watch tiki vẫn tạo được. Sửa ngưỡng watch Shopee đã có (upsert) không bị chặn.
  - Service: monkeypatch `SHOPEE_DAILY_PAGE_BUDGET=4` với 2 sản phẩm Shopee đã có watch → (24h × 3 / 3.2 ≥ 12h) watch Shopee **mới** ném `ShopeeOverloaded`. Watch trên sản phẩm Shopee đã có người theo dõi vẫn được tạo (không làm tăng tải).
  - API: POST watch Shopee thứ 6 → 409 và detail bằng `SHOPEE_LIMIT_MSG.format(n=5)`. PATCH bật lại khi đã đủ 5 → 409.
  - Bot: `/watch <link shopee> 500k` khi quá tải → reply bằng `SHOPEE_OVERLOADED_MSG`.
- [ ] **Step 2: Chạy.** Expected: FAIL.
- [ ] **Step 3: Cài** trong `create_watch` sau khi khóa product, chỉ khi `is_agent_shop(product["shop"])` và watch hiện tại của user trên product này chưa active:
  - Đếm watch Shopee đang bật của user (trừ product này).
  - Đếm `count_watched_products('shopee')`, cộng 1 nếu product chưa có watch nào đang bật. Tính interval; nếu quá tải thì ném lỗi.
  - Route và bot map 2 lỗi mới ra 2 câu chữ trên.
- [ ] **Step 4: Chạy 3 file test.** Expected: PASS.
- [ ] **Step 5: Commit** `feat: giới hạn theo dõi Shopee (5/người, chặn khi quá tải)`.

### Task 8: Hiển thị (tin Telegram, web, /help) và metric máy đọc

**Files:**
- Modify: `app/alerts/messages.py` (`price_alert_text` thêm `pre_voucher_price`, `voucher_info`), `app/alerts/service.py` (truyền 2 giá trị từ snapshot), `app/main.py` (`/help`), `app/metrics.py` (`scheduler_registry` nhận `agent: dict | None`), `app/scheduler.py`, `web/src/pages/ProductPage.tsx`, `web/src/pages/HomePage.tsx` (danh sách sàn), `web/src/components/ShopeePriceNote.tsx` (mới)
- Test: `tests/test_alert_service.py` (hoặc test messages hiện có), `tests/test_scheduler.py`, `web/src/pages/ProductPage.test.tsx`, `web/src/pages/HomePage.test.tsx`

**Interfaces:**
- Produces:
  - `voucher_line(pre_voucher_price: int | None, voucher_info: dict | None) -> str | None` trong `messages.py`.
  - Gauge Pushgateway: `shopee_agent_last_seen_timestamp_seconds`, `shopee_agent_status{status}` (1 cho status hiện tại, 0 cho các status còn lại trong `ok|needs_login|captcha|paused|unknown`), `shopee_agent_pages_today`, `shopee_watch_interval_seconds`.
  - `agent_snapshot(conn, now) -> dict` trong `app/shopee/agent.py`.

- [ ] **Step 1: Viết test**
  - Tin Shopee có voucher chứa đúng chuỗi `Giá sau voucher (voucher công khai)`, `mã shop NV9S3432 (−5.000 đ)` và `Giá shop: 144.000 đ`. Tin tiki không có các dòng này.
  - Có `platform_voucher` thì thêm `+ mã Shopee`. Không voucher nào thì không có dòng "mã".
  - `scheduler_registry(..., agent={"last_seen": ts, "status": "captcha", "pages_today": 12, "interval_seconds": 10800})` sinh đủ 4 gauge, `shopee_agent_status{status="captcha"} == 1`, `{status="ok"} == 0`. `agent=None` thì không có gauge shopee.
  - Web ProductPage với `shop: 'shopee'`:
    - nhãn "Giá sau voucher (voucher công khai)", có "Giá shop" và mã voucher;
    - `last_checked_at` cũ hơn 6 giờ thì hiện "Máy đọc Shopee đang tạm gián đoạn — giá có thể chưa mới";
    - sản phẩm tiki không có các chữ này.
  - HomePage liệt kê "Shopee".
- [ ] **Step 2: Chạy** pytest các file trên và `cd web && npm test`. Expected: FAIL.
- [ ] **Step 3: Cài.**
  - `/help` thêm "Shopee" vào danh sách sàn của `/watch`.
  - Ngưỡng "gián đoạn" trên web = 2 × 3h = 6h (hằng số trong component).
  - Trong `scheduler.main`: lấy `agent_snapshot`, interval tính bằng `shopee_watch_interval(count_watched_products(...))`. Lỗi DB ở bước này chỉ log, không làm hỏng scheduler (cùng kiểu với purge session).
- [ ] **Step 4: Chạy** toàn bộ pytest, `npm test`, `npm run lint`, `npm run build`. Expected: PASS, lint 0 cảnh báo.
- [ ] **Step 5: Commit** `feat: hiển thị giá sau voucher Shopee và metric máy đọc`.

### Task 9: Extension: map dữ liệu và nhận diện chặn (thuần, có test)

**Files:**
- Create: `extension/package.json`, `extension/tsconfig.json`, `extension/vitest.config.ts`, `extension/src/shopee/mapPdp.ts`, `extension/src/shopee/detectBlock.ts`, `extension/test/mapPdp.test.ts`, `extension/test/detectBlock.test.ts`, `extension/test/fixtures/*.json` (copy từ Task 1), `extension/.gitignore`
- Modify: `.github/workflows/ci.yaml` (job `extension`: `npm ci`, `npm run lint`, `npm test`, `npm run build`, upload artifact `extension.zip`)

**Interfaces:**
- Produces:
  - `type AgentProductData = { title: string; price: number; pre_voucher_price: number | null; list_price: number | null; in_stock: boolean; image_url: string | null; voucher_info: VoucherInfo | null }`.
  - `type VoucherInfo = { shop_voucher: { code: string; discount: number } | null; platform_voucher: { code: string | null; discount: number | null } | null }`.
  - `mapPdp(body: unknown, expectedItemId: string): { ok: true; data: AgentProductData } | { ok: false; reason: 'other_item' | 'parse_error' | 'blocked' }`.
  - `detectBlock(url: string): 'captcha' | 'needs_login' | null`.
  - `SHOPEE_UNIT = 100000`.

- [ ] **Step 1: Viết test** (Vitest)
  - `maps voucher fixture`: `get_pc_voucher.json` → `price` = `product_price.price.single_value / 1e5`, `pre_voucher_price` = `item.price / 1e5`, `voucher_info.shop_voucher.code` khớp fixture, `image_url` bắt đầu bằng `https://down-vn.img.susercontent.com/file/`.
  - `maps range price`: `get_pc_range.json`, hoặc bản sửa với `single_value: -1` → `price` = `range_min / 1e5`, `> 0`.
  - `falls back to item price when no final price`: bỏ `product_price` → `price` = `item.price_min / 1e5`, `pre_voucher_price` = cùng giá trị đó, `voucher_info` null.
  - `ignores get_pc of a different item`: `expectedItemId` khác → `{ok:false, reason:'other_item'}`.
  - `body with error 90309999 is blocked` → `reason: 'blocked'`. Thiếu `data.item` → `parse_error`.
  - `in_stock` theo trường tồn kho ghi trong `tests/fixtures/shopee/README.md`.
  - `detectBlock`: `https://shopee.vn/verify/traffic?...` → `captcha`; `https://shopee.vn/buyer/login?next=...` → `needs_login`; trang sản phẩm → `null`.
- [ ] **Step 2: Chạy** `cd extension && npm install && npm test`. Expected: FAIL (module chưa có).
- [ ] **Step 3: Cài 2 hàm.** Dev dependencies chỉ gồm `typescript`, `esbuild`, `vitest`, `@types/chrome`, `oxlint`. Script `build` chạy `node build.mjs` (Task 10 tạo file này; ở Task 9 cho build là no-op trả 0 nếu chưa có `build.mjs`).
- [ ] **Step 4: Chạy** `npm test` và `npm run lint`. Expected: PASS, 0 cảnh báo.
- [ ] **Step 5: Commit** `feat(extension): map get_pc và nhận diện chặn, kèm CI`.

### Task 10: Extension: chạy thật (service worker, content script, popup/options)

**Files:**
- Create: `extension/manifest.json`, `extension/build.mjs`, `extension/src/background.ts`, `extension/src/agentLoop.ts`, `extension/src/api.ts`, `extension/src/content/observer.main.ts`, `extension/src/content/relay.ts`, `extension/src/ui/options.html`, `extension/src/ui/options.ts`, `extension/src/ui/popup.html`, `extension/src/ui/popup.ts`, `extension/test/agentLoop.test.ts`

**Interfaces:**
- Consumes: `mapPdp`, `detectBlock` (Task 9). API ở Task 6.
- Produces:
  - `runOnce(deps: LoopDeps): Promise<LoopOutcome>` trong `agentLoop.ts`.
  - `LoopDeps = { api: AgentApi; tabs: TabDriver; state: StateStore; now(): number }`.
  - `LoopOutcome = 'paused' | 'idle' | 'done' | 'blocked' | 'error'`.
  - `AgentApi = { heartbeat(b): Promise<AgentConfig>; claim(): Promise<AgentJob | null>; result(r): Promise<void> }`.
  - `TabDriver = { openAndCapture(url: string, itemId: string, timeoutMs: number): Promise<{ finalUrl: string; body: unknown | null }> }`.

- [ ] **Step 1: Viết test `agentLoop.test.ts`** (fake deps, không cần Chrome)
  - `paused state sends heartbeat paused and never claims`.
  - `blocked state (captcha) sends heartbeat captcha and never claims until resume()`.
  - `ok → claim null → 'idle'`.
  - `ok → job → capture body maps ok → result ok with data → 'done'`.
  - `capture finalUrl is verify page → result captcha, state becomes captcha → 'blocked'`.
  - `capture times out (body null) → result parse_error → 'done'`.
  - `api.result throws network error → retried once with same job_id, then 'error'`.
- [ ] **Step 2: Chạy** `npm test`. Expected: FAIL.
- [ ] **Step 3: Cài.**
  - `manifest.json`: MV3; `permissions: ["alarms","storage","tabs","scripting"]`; `host_permissions: ["https://shopee.vn/*"]`; `optional_host_permissions: ["http://*/*","https://*/*"]`. Options page xin quyền cho đúng origin API khi lưu.
  - Content scripts:
    - `observer.main.ts` (`world: "MAIN"`, `run_at: "document_start"`, `matches: ["https://shopee.vn/*"]`): bọc `window.fetch` và `XMLHttpRequest`. **Chỉ** clone và đọc body response có URL chứa `/api/v4/pdp/get_pc`. Request và response trả về cho trang **giữ nguyên**. Gửi `window.postMessage({source:'pricebot', kind:'get_pc', body})`.
    - `relay.ts` (ISOLATED): chuyển message đó sang `chrome.runtime.sendMessage`.
  - `background.ts`:
    - `chrome.alarms.create('tick', {periodInMinutes: 1})`; mỗi tick gọi `runOnce`.
    - `TabDriver` dùng **một tab cố định** (id lưu trong storage; mất thì tạo lại trong cửa sổ riêng, `active:false`). Mỗi job: `chrome.tabs.update(url)`, chờ message `get_pc` có `item.item_id == itemId` hoặc hết 30 giây, rồi đọc `tab.url` làm `finalUrl`.
  - Options: API base URL và token, lưu `chrome.storage.local`.
  - Popup: trạng thái, số trang hôm nay, lỗi gần nhất, nút "Tạm dừng" / "Tiếp tục". "Tiếp tục" đặt state `ok` và gửi heartbeat ngay.
  - `build.mjs`: esbuild bundle từng entry ra `extension/dist/`, copy `manifest.json` và html, rồi zip ra `extension/extension.zip`.
- [ ] **Step 4: Chạy** `npm test`, `npm run lint`, `npm run build`. Expected: PASS, `dist/manifest.json` tồn tại.
- [ ] **Step 5: Thử tay** (chủ dự án có mặt; bỏ qua nếu vắng và ghi vào ledger):
  1. Chạy API cục bộ với `AGENT_TOKEN=dev`, có một sản phẩm Shopee đến hạn.
  2. Load unpacked `extension/dist`, nhập URL và token.
  3. Kết quả mong đợi: trong ≤ 2 phút, sản phẩm có `current_price`, `pre_voucher_price`, `voucher_info`.
- [ ] **Step 6: Commit** `feat(extension): vòng lặp máy đọc, observer chỉ-đọc, popup/options`.

### Task 11: GitOps, cảnh báo, dashboard, README

**Files (repo `price-bot-gitops`, nhánh `feat/shopee-agent` từ `origin/main`):**
- Modify: `charts/price-bot/values.yaml` (khối `shopee: {dailyPageBudget: 400, minPageGapSeconds: 20, watchIntervalSeconds: 10800, watchLimit: 5}`), `charts/price-bot/templates/api.yaml` (env `SHOPEE_*`; `AGENT_TOKEN` từ `secretKeyRef {name: .Values.secretName, key: AGENT_TOKEN, optional: true}`), `charts/price-bot/templates/monitoring.yaml`, `charts/price-bot/dashboards/product-tracker.json`, `scripts/check_chart.py`, `README.md`
- Modify (repo app): `README.md` (mục "Dựng máy đọc Shopee")

**Interfaces:**
- Consumes: tên metric ở Task 8 và biến env ở Task 5.

- [ ] **Step 1: Viết kiểm tra** `check_phase5a(rendered)` trong `check_chart.py`:
  - Deployment api có env `SHOPEE_DAILY_PAGE_BUDGET="400"` và `AGENT_TOKEN` với `secretKeyRef.optional == true`.
  - PrometheusRule có `ShopeeAgentOffline`, expr dùng `time() - shopee_agent_last_seen_timestamp_seconds > 1800`, `for: 5m`.
  - PrometheusRule có `ShopeeAgentBlocked`, expr dùng `shopee_agent_status{status=~"captcha|needs_login"} == 1`, `for: 10m`.
  - Dashboard có hàng tiêu đề "Shopee agent" với panel dùng `shopee_agent_pages_today` và `shopee_watch_interval_seconds`.
  - Không có giá trị token nào trong values.
- [ ] **Step 2: Chạy** `PYTHONIOENCODING=utf-8 python scripts/check_chart.py`. Expected: FAIL ở `check_phase5a`.
- [ ] **Step 3: Cài** template, rule, panel (sửa bằng script sinh JSON như giai đoạn 4).
  - README gitops: thêm `AGENT_TOKEN` vào Secret (lệnh `kubectl patch secret` chạy trên VM, token sinh bằng `openssl rand -hex 32`).
  - README app, mục "Dựng máy đọc Shopee":
    - chuẩn bị máy: Windows không ngủ, Chrome tự mở khi khởi động, đăng nhập tài khoản Shopee phụ;
    - `npm run build` rồi load unpacked;
    - Options: nhập `http://pricebot.local:<PORT>` và token, cấp quyền;
    - kiểm tra trên Grafana;
    - khi nhận tin captcha: giải trên chính Chrome đó, rồi bấm "Tiếp tục".
- [ ] **Step 4: Chạy** `check_chart.py`, rồi render và kubeconform như giai đoạn 4. Expected: OK, 0 invalid.
- [ ] **Step 5: Commit** (2 repo) `feat: chart, cảnh báo và dashboard cho máy đọc Shopee` và `docs: dựng máy đọc Shopee`.
