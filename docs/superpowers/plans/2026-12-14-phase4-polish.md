# Giai đoạn 4 — Hoàn thiện: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Thêm nhãn giá, "Giảm giá mạnh 24h", lệnh bot `/watch` `/unwatch` `/mywatches`, dashboard Grafana, HPA cho API (tắt mặc định), và sửa 10 lỗi nhỏ còn lại của giai đoạn 3.

**Architecture:**
- Nhãn giá là hàm thuần trong `app/products/labels.py`, được tính trong `GET /api/products/{id}`.
- "Giảm mạnh 24h" là một truy vấn SQL, trả qua `GET /api/products/top-drops`.
- Logic tạo watch tách ra `app/watches/service.py`, dùng chung cho API và bot. Giới hạn 30 watch được giữ nguyên tử bằng cách khóa dòng `users`.
- Bot (`app.main`) mở thêm client redis-queue và httpx để cào ngay sản phẩm mới.
- Dashboard là JSON nằm trong chart, đưa vào ConfigMap có nhãn `grafana_dashboard: "1"` ở namespace `monitoring` để sidecar của Grafana tự nạp.

**Tech Stack:** Python 3.12, FastAPI, asyncpg, aiogram 3, redis.asyncio, React 19 + TanStack Query, Helm, kube-prometheus-stack.

**Spec:** `docs/superpowers/specs/2026-12-09-product-price-tracker-design.md` (6.4, 6.7 "Nhãn giá", 6.9, 6.10, 6.11, 6.12 mục 4)

## Global Constraints

- Nhãn giá cần ≥ 14 ngày dữ liệu; nếu chưa đủ thì hiển thị "Chưa đủ dữ liệu".
- "Giá tốt": giá hiện tại ≤ giá thấp nhất 90 ngày × 1.02.
- "Nghi sale ảo": trong 30 ngày qua giá từng bị nâng lên ≥ 10% rồi mới giảm, và giá hiện tại không thấp hơn mức trước khi nâng. Logic nằm phía API.
- Còn lại: "Bình thường".
- HPA cho `api` theo CPU chỉ bật sau khi xác nhận hoặc cài metrics-server.
- `limits` mỗi pod Python ≤ 256Mi.
- Tiếng Việt, tiền dạng `95.000.000 đ`. Responsive cho điện thoại.
- Cấm spam người dùng. Không đưa secret vào Git. Không đổi hành vi các lệnh bot cũ (`/track`, `/list`, …).
- Các cờ chart mới mặc định tắt nếu cần image mới. Riêng dashboard và env của bot có thể bật ngay.

## Review Focus

1. Sản phẩm mới chưa có dòng giá, hoặc chưa đủ 14 ngày, hoặc `current_price` null (hết hàng hoặc đang lỗi) → nhãn `insufficient_data`, không lỗi 500.
2. Giá tăng vĩnh viễn (100 → 120, giữ nguyên) hoặc dao động nhỏ dưới 10% → nhãn `normal`, không bị gắn "Nghi sale ảo".
3. `/watch` nhận link không hỗ trợ, giá rác (`abc`, `-5`, `0`), sản phẩm đã theo dõi, hoặc là watch thứ 31 → trả lời tiếng Việt rõ ràng, không crash handler. Tên sản phẩm chứa `<` `&` phải được escape trong tin HTML.
4. `/watch` khi redis-queue sập vẫn tạo được watch (đẩy job thất bại thì scheduler nhặt sau).
5. Route `GET /api/products/top-drops` không bị `/{product_id}` nuốt (trả 200, không phải 422). HPA bật thì Deployment `api` không có trường `replicas`, để ArgoCD không kéo số pod về 1.

---

### Task 1: Nhãn giá (backend)

**Files:**
- Create: `app/products/labels.py`, `tests/test_price_labels.py`
- Modify: `app/products/repo.py` (thêm `label_inputs`), `app/api/schemas.py` (`PriceLabel`, `ProductDetail.price_label`), `app/api/routes/products.py` (`get_product`), `tests/test_products_api.py`, `openapi.json`

**Interfaces:**
- Produces: `PriceLabel = Literal["good", "fake_sale", "normal", "insufficient_data"]` (khai báo trong `app/products/labels.py` và tái dùng trong schemas).
- Produces: `price_label(current: int | None, min_90d: int | None, first_recorded_at: datetime | None, prices_30d: list[int], now: datetime) -> PriceLabel`
- Produces: `repo.label_inputs(conn, product_id, now) -> tuple[datetime | None, list[int]]` trả về (thời điểm dòng giá đầu tiên, các giá theo thứ tự thời gian gồm dòng cuối cùng trước `now-30d` làm mốc rồi tới mọi dòng từ `now-30d`).
- Produces: `ProductDetail.price_label: PriceLabel`

Thuật toán (đây là ruling, người xây được phép tinh chỉnh ngưỡng):
- `MIN_HISTORY = 14 ngày`, `GOOD_FACTOR = 1.02`, `RAISE_MIN = 1.10`, `DROP_FROM_PEAK = 0.97`.
- Trả `insufficient_data` khi:
  - `current` là None;
  - hoặc `first_recorded_at` là None;
  - hoặc `now - first_recorded_at < MIN_HISTORY`.
- Kiểm tra "sale ảo" (`fake_sale`) **trước** "giá tốt", vì nhãn cảnh báo cái banner giảm giá:
  - Duyệt từng điểm `j` trong `prices_30d`; đặt `pre = min(prices_30d[:j])`.
  - Nếu cả ba điều kiện sau cùng đúng thì trả `fake_sale`:
    - `prices_30d[j] ≥ pre × RAISE_MIN`;
    - `current ≤ prices_30d[j] × DROP_FROM_PEAK` (đã giảm ít nhất 3% từ đỉnh);
    - `current ≥ pre`.
- Trả `good` khi `min_90d` có giá trị và `current ≤ min_90d × GOOD_FACTOR`.
- Còn lại trả `normal`.

- [ ] **Step 1: Viết test thuần trong `tests/test_price_labels.py`**

Dùng `NOW = datetime(2026, 12, 30, tzinfo=timezone.utc)` và `OLD = NOW - timedelta(days=20)`.

```python
def test_insufficient_when_history_short():
    assert price_label(100, 100, NOW - timedelta(days=13), [100], NOW) == "insufficient_data"
def test_insufficient_when_no_price_or_no_rows():
    assert price_label(None, 100, OLD, [100], NOW) == "insufficient_data"
    assert price_label(100, None, None, [], NOW) == "insufficient_data"
def test_good_within_2_percent_of_90d_low():
    assert price_label(102, 100, OLD, [110, 105, 102], NOW) == "good"
    assert price_label(103, 100, OLD, [110, 105, 103], NOW) == "normal"
def test_fake_sale_raise_then_discount_back():
    assert price_label(100, 100, OLD, [100, 120, 100], NOW) == "fake_sale"
    assert price_label(105, 100, OLD, [100, 115, 120, 105], NOW) == "fake_sale"
def test_permanent_increase_is_normal():
    assert price_label(120, 100, OLD, [100, 120, 120], NOW) == "normal"
def test_small_wiggle_is_normal():
    assert price_label(104, 98, OLD, [100, 108, 104], NOW) == "normal"
def test_real_discount_below_pre_raise_is_good():
    assert price_label(90, 90, OLD, [100, 120, 90], NOW) == "good"
```

- [ ] **Step 2:** Chạy `.superpowers/sdd/pt.sh tests/test_price_labels.py -q`. Expected: FAIL (`ModuleNotFoundError: app.products.labels`).
- [ ] **Step 3:** Viết `app/products/labels.py` theo thuật toán trên.
- [ ] **Step 4:** Chạy lại lệnh ở Step 2. Expected: 7 passed.
- [ ] **Step 5: Viết test API trong `tests/test_products_api.py`**
  - `test_detail_label_insufficient_for_new_product`: sản phẩm có 1 dòng giá ghi hôm nay → `price_label == "insufficient_data"`.
  - `test_detail_label_good_with_old_history`: chèn dòng `product_prices` với `recorded_at = now - 20 ngày` giá 110 và một dòng hôm nay giá 100, đặt `current_price = 100` → `"good"`.
  - `test_detail_label_null_price`: `current_price` NULL → `"insufficient_data"`.
- [ ] **Step 6:** Chạy test, xác nhận FAIL. Thêm `repo.label_inputs` (hai truy vấn: `MIN(recorded_at)`; giá mốc cùng các giá trong 30 ngày, theo thứ tự `recorded_at`). Thêm trường vào schema. Route gọi `price_label(row["current_price"], stats["min_90d"], first, prices, now)`.
- [ ] **Step 7:** Chạy `.superpowers/sdd/pt.sh tests/test_price_labels.py tests/test_products_api.py -q`. Expected: tất cả pass. Xuất lại `openapi.json` bằng `.venv/Scripts/python scripts/export_openapi.py`.
- [ ] **Step 8:** Commit `feat(api): add price labels (good / fake sale / normal / insufficient data)`.

### Task 2: API "Giảm giá mạnh 24h"

**Files:**
- Modify: `app/products/repo.py` (`top_drops`), `app/api/schemas.py` (`ProductDrop`), `app/api/routes/products.py`, `tests/test_products_api.py`, `tests/test_product_repo.py`, `openapi.json`

**Interfaces:**
- Produces: `repo.top_drops(conn, now, min_percent: float, limit: int) -> list[asyncpg.Record]`. Mỗi record là một dòng `products.*` cộng thêm hai cột `previous_price` và `drop_percent`.
- Produces: `GET /api/products/top-drops?limit=8` (từ 1 đến 20, mặc định 8) trả `list[ProductDrop]`, với `ProductDrop = {product: ProductOut, previous_price: int, drop_percent: float}` (`drop_percent` làm tròn 1 chữ số thập phân).
- Hằng `DROP_24H_MIN_PERCENT = 5.0` đặt trong `app/products/repo.py`.

Định nghĩa: `previous_price` là giá đang có hiệu lực 24 giờ trước, tức dòng `product_prices` gần nhất có `recorded_at ≤ now − 24h` (dùng `LATERAL`). Một sản phẩm được tính khi thỏa đủ:
- `status = 'active'`;
- `in_stock IS TRUE`;
- `current_price` khác NULL;
- `current_price < previous_price`;
- mức giảm ≥ `min_percent`.

Sắp xếp theo `drop_percent` giảm dần, rồi theo `id`.

- [ ] **Step 1: Viết test repo trong `tests/test_product_repo.py`**
  - `test_top_drops_compares_with_price_24h_ago`: sản phẩm A có giá 100 lúc −30h, hiện 80 → `drop_percent == 20.0`, `previous_price == 100`.
  - Sản phẩm B giảm 3% → không có mặt.
  - Sản phẩm C chỉ có dòng giá lúc −2h → không có mặt.
  - Sản phẩm D giảm 30% nhưng `in_stock = false` → không có mặt.
  - Sản phẩm E giảm 30% nhưng `status = 'broken'` → không có mặt.
  - `test_top_drops_orders_and_limits`: 3 sản phẩm giảm 10%, 30%, 20% với `limit=2` → nhận `[30, 20]`.
- [ ] **Step 2: Viết test API**
  - `test_top_drops_route_not_shadowed`: `GET /api/products/top-drops` → 200, body dạng list.
  - `test_top_drops_limit_validation`: `?limit=0` → 422; `?limit=21` → 422.
- [ ] **Step 3:** Chạy `.superpowers/sdd/pt.sh tests/test_product_repo.py tests/test_products_api.py -q -k top_drops`. Expected: FAIL.
- [ ] **Step 4:** Implement repo, schema và route. Route phải khai báo **trước** `/{product_id}`.
- [ ] **Step 5:** Chạy lại lệnh ở Step 3. Expected: pass. Xuất lại `openapi.json`.
- [ ] **Step 6:** Commit `feat(api): add 24h biggest price drops endpoint`.

### Task 3: Web: nhãn giá và "Giảm giá mạnh 24h"

**Files:**
- Create: `web/src/components/PriceLabelBadge.tsx`, `web/src/components/TopDrops.tsx`, `web/src/components/TopDrops.test.tsx`, `web/src/components/PriceLabelBadge.test.tsx`
- Modify: `web/src/lib/api-types.ts` (chạy `npm run gen:api`), `web/src/lib/api.ts` (`ProductDrop`, `PriceLabel`, `fetchTopDrops()`), `web/src/pages/ProductPage.tsx`, `web/src/pages/HomePage.tsx`, `web/src/test/fixtures.ts`, các test hiện có đang mock product detail hoặc `/api/products/*`

**Interfaces:**
- Consumes: `ProductDetail.price_label` (Task 1), `GET /api/products/top-drops` (Task 2).
- Produces: `PRICE_LABEL_TEXT: Record<PriceLabel, string>` = `{good: 'Giá tốt', fake_sale: 'Nghi sale ảo', normal: 'Bình thường', insufficient_data: 'Chưa đủ dữ liệu'}`.

Copy hiển thị:
- Badge nằm cạnh giá hiện tại. Màu: `good` xanh lá, `fake_sale` đỏ, hai nhãn còn lại xám.
- Nhãn `fake_sale` có `title` giải thích: "Giá từng bị nâng lên ít nhất 10% trong 30 ngày qua rồi mới giảm".
- Nhãn `insufficient_data` có `title`: "Cần ít nhất 14 ngày lịch sử giá".
- Trang chủ có mục tiêu đề **"Giảm giá mạnh 24h"**, nằm dưới ô dán link. Mỗi thẻ là một link tới `/p/{id}` gồm: ảnh, tên (tối đa 2 dòng), tên sàn, giá cũ gạch ngang, giá mới, badge `-{drop_percent}%`.
- Danh sách rỗng → hiện "Chưa có sản phẩm nào giảm mạnh trong 24 giờ qua.". API lỗi → ẩn cả mục, không làm hỏng trang chủ.

- [ ] **Step 1: Viết test**
  - `PriceLabelBadge.test.tsx`: render đúng 4 chữ.
  - `TopDrops.test.tsx` gồm 3 case:
    - Có dữ liệu: thấy tên sản phẩm, `-20%`, `100.000 đ` và `80.000 đ`, link `/p/3`.
    - Rỗng: thấy câu trống.
    - API 500: không thấy tiêu đề "Giảm giá mạnh 24h".
  - `ProductPage.test.tsx`: thấy "Chưa đủ dữ liệu" khi `price_label = insufficient_data`.
- [ ] **Step 2:** Chạy `cd web && npx vitest run`. Expected: FAIL ở các test mới.
- [ ] **Step 3:** Chạy `npm run gen:api` rồi implement. Mock `/api/products/top-drops` trả `[]` trong `HomePage.test.tsx`.
- [ ] **Step 4:** Chạy `npm test && npm run lint && npm run build`. Expected: test pass, 0 cảnh báo, build OK.
- [ ] **Step 5:** Commit `feat(web): show price label and 24h biggest drops on home`.

### Task 4: Watch service dùng chung, giới hạn nguyên tử, khóa watcher (lỗi nhỏ GĐ3: 2, 3)

**Files:**
- Create: `app/watches/service.py`, `tests/test_watches_service.py`
- Modify: `app/api/routes/watches.py` (dùng service), `app/watches/repo.py` (`active_watchers` thêm `FOR UPDATE OF w`), `tests/test_watches_repo.py`

**Interfaces:**
- Produces: `class WatchLimitReached(Exception)`, `class ProductNotFound(Exception)`.
- Produces: `async def create_watch(pool, chat_id: int, product_id: int, target_price: int | None, notify_any_drop: bool, now: datetime, limit: int) -> tuple[asyncpg.Record, asyncpg.Record, bool]`, trả `(watch, product, created)`. Hàm chạy trong một transaction:
  - `SELECT 1 FROM users WHERE chat_id=$1 FOR UPDATE`;
  - kiểm tra có sản phẩm, nếu không thì `ProductNotFound`;
  - `count_active(exclude_product_id)`, nếu ≥ `limit` thì `WatchLimitReached`;
  - `upsert_watch`;
  - `start_watching`.
- Produces: `async def reactivate_allowed(conn, chat_id, product_id, limit) -> bool`, dùng trong PATCH khi bật lại. Hàm khóa dòng user giống như trên, và PATCH chạy trong transaction.
- Route API giữ nguyên status code và message (201/200/404/409/422).

- [ ] **Step 1: Viết test trong `tests/test_watches_service.py`**
  - `test_parallel_creates_cannot_exceed_limit`: user có `limit - 1` watch đang bật; `asyncio.gather` 5 lời gọi `create_watch` cho 5 sản phẩm khác nhau, dùng `return_exceptions=True` → đúng 1 thành công, 4 lỗi `WatchLimitReached`; `count_active == limit`.
  - `test_create_unknown_product_raises`.
- [ ] **Step 2: Viết test trong `tests/test_watches_repo.py`**
  - `test_active_watchers_locks_rows_until_commit`: trong một transaction (conn A) gọi `active_watchers`, sau đó từ pool chạy `update_watch(... {"target_price": 1})` bọc `asyncio.wait_for(..., 0.5)` → `TimeoutError`.
  - Commit A xong, update phải hoàn tất.
- [ ] **Step 3:** Chạy `.superpowers/sdd/pt.sh tests/test_watches_service.py tests/test_watches_repo.py -q`. Expected: FAIL.
- [ ] **Step 4:** Implement. Đổi route sang dùng service và bắt exception để trả đúng status code cũ.
- [ ] **Step 5:** Chạy `.superpowers/sdd/pt.sh tests/test_watches_service.py tests/test_watches_repo.py tests/test_watches_api.py tests/test_alert_service.py -q`. Expected: pass.
- [ ] **Step 6:** Commit `fix(watches): atomic watch limit and lock watchers during alert evaluation`.

### Task 5: Lệnh bot `/watch`, `/unwatch`, `/mywatches`

**Files:**
- Create: `app/bot/__init__.py`, `app/bot/watch_commands.py`, `tests/test_bot_watch_commands.py`
- Modify: `app/main.py` (đăng ký handler, tạo `queue = create_queue_client()` và `http = httpx.AsyncClient(timeout=10, follow_redirects=True, headers={"User-Agent": settings.SHOP_USER_AGENT})`, đóng cả hai trong `finally`, cập nhật `/help`)

**Interfaces:**
- Consumes: `service.create_watch`, `WatchLimitReached` (Task 4); `resolve_and_parse`, `UnsupportedUrl`; `products_repo.upsert_product`, `defer_product`, `CLAIM_LEASE`; `enqueue_new_product`, chuyển từ `app/api/products.py` sang `app/queue/streams.py` và giữ re-export để code cũ chạy được; `watches_repo.delete_watch`, `list_watches`; `within_rate_limit`.
- Produces: `parse_price_arg(s: str) -> int | None`. Hàm chấp nhận:
  - `30000000`, `30.000.000`, `30,000,000`;
  - `30tr`, `30.5tr`, `30 triệu`;
  - `500k`.
  
  Hàm trả None khi giá trị ≤ 0 hoặc không parse được.
- Produces: `async def watch_reply(ctx: BotCtx, chat_id: int, username: str | None, text: str, now: datetime) -> str`, `async def unwatch_reply(ctx, chat_id, text) -> str`, `async def mywatches_reply(ctx, chat_id) -> str`. Mọi chuỗi trả về là HTML đã escape.
- Produces: `@dataclass BotCtx(pool, queue, http)`.

Copy (đây là ruling):
- `/watch` không có tham số → "Cú pháp: <code>/watch &lt;link&gt; [giá]</code>\nVí dụ: <code>/watch https://tiki.vn/... 30tr</code>\nKhông nhập giá thì bot báo mỗi khi giá giảm từ 1%."
- Giá sai → "Giá không hợp lệ. Ví dụ: 30000000, 30.000.000, 30tr, 500k."
- Link không hỗ trợ → dùng `UNSUPPORTED_MSG` của API.
- Quá giới hạn → `limit_msg()`.
- Gửi quá nhanh → "Bạn thêm theo dõi quá nhanh, vui lòng thử lại sau ít phút." Giới hạn dùng khóa `ratelimit:botwatch:{chat_id}` với `PRODUCT_ADD_LIMIT` / `PRODUCT_ADD_WINDOW_SECONDS`.
- Thành công:
  - "✅ Đang theo dõi: <b>{title hoặc 'sản phẩm'}</b>"
  - Thêm một trong hai dòng: "Báo khi giá ≤ {fmt_vnd}" hoặc "Báo mỗi khi giá giảm từ 1%".
  - Nếu có `PUBLIC_BASE_URL`, thêm dòng "Lịch sử giá: {url}/p/{id}".
  - Cuối cùng: "Bỏ theo dõi: /unwatch {watch_id}".
  - Sản phẩm mới chưa có tên → thêm dòng "Bot đang lấy giá, vài phút nữa sẽ có."
- Có giá → `target_price = giá`, `notify_any_drop = False`. Không giá → `target_price = None`, `notify_any_drop = True`.
- Gọi `ensure_user` trước để FK `watches.chat_id` hợp lệ.
- `/unwatch <id>` → "🗑️ Đã bỏ theo dõi #{id}." hoặc "❌ Không tìm thấy theo dõi #{id}.". Cú pháp sai → "Cú pháp: <code>/unwatch &lt;id&gt;</code>".
- `/mywatches`:
  - Rỗng → "Bạn chưa theo dõi sản phẩm nào. Dùng /watch &lt;link&gt; để bắt đầu."
  - Ngược lại, mỗi watch một dòng: `#{id} • {title} — {giá hiện tại hoặc 'chưa có giá'} • {≤ ngưỡng | báo khi giảm}{' • tạm dừng' nếu không active}`.
  - Cuối danh sách thêm link `/me/watches` nếu có `PUBLIC_BASE_URL`.

- [ ] **Step 1: Viết test trong `tests/test_bot_watch_commands.py`**

Dùng `db_pool`, `queue`, `httpx.MockTransport`.
- `test_parse_price_arg` gồm các bộ: `("30tr", 30_000_000)`, `("30.5tr", 30_500_000)`, `("500k", 500_000)`, `("30.000.000", 30_000_000)`, `("abc", None)`, `("0", None)`, `("-5", None)`.
- `test_watch_creates_product_and_watch`: link Tiki dạng `https://tiki.vn/p123.html?spid=456` (theo fixture hiện có) với giá `30tr` → trả lời chứa "✅" và "30.000.000 đ"; DB có watch với `target_price = 30000000`; stream `crawl:products` có 1 job.
- `test_watch_without_price_notifies_any_drop`.
- `test_watch_unsupported_link` và `test_watch_bad_price` → đúng message, DB không có watch.
- `test_watch_limit`: `WATCH_LIMIT = 1`, gọi `/watch` 2 lần với 2 link → lần 2 nhận `limit_msg()`.
- `test_watch_queue_down_still_creates_watch`: `ctx.queue` trỏ tới cổng đóng → vẫn có watch và trả lời có "✅".
- `test_mywatches_escapes_title`: title `"<b>X & Y</b>"` → trả lời chứa `&lt;b&gt;X &amp; Y&lt;/b&gt;`.
- `test_unwatch_other_users_watch_not_found`.
- [ ] **Step 2:** Chạy `.superpowers/sdd/pt.sh tests/test_bot_watch_commands.py -q`. Expected: FAIL (`ModuleNotFoundError`).
- [ ] **Step 3:** Implement và nối vào `app/main.py`.
- [ ] **Step 4:** Chạy `.superpowers/sdd/pt.sh tests/test_bot_watch_commands.py tests/test_products_api.py tests/test_admin_reset.py -q` và `.venv/Scripts/ruff check app tests`. Expected: pass, sạch.
- [ ] **Step 5:** Commit `feat(bot): add /watch, /unwatch and /mywatches commands`.

### Task 6: Lỗi nhỏ GĐ3 phía backend (1, 4, 6, 9, 10)

**Files:**
- Modify: `app/api/schemas.py` (`TelegramLoginRequest`: `id`, `auth_date`, `hash` thành `| None = None`), `app/auth/telegram.py` (thiếu trường thì `InvalidLogin`; giá trị bool ghi thành `true`/`false`), `app/products/repo.py` (xóa `record_success`), `tests/test_product_repo.py` (dùng helper test `_record(pool, ...)`, chạy `record_success_locked` trong transaction có `FOR UPDATE`), `app/notifier.py` (heartbeat), `tests/test_auth.py`, `tests/test_auth_api.py`, `tests/test_product_worker.py`, `tests/test_notifier.py`

**Interfaces:**
- Produces: `HEARTBEAT_FILE = Path(os.getenv("NOTIFIER_HEARTBEAT_FILE", "/tmp/notifier-alive"))`. Notifier `touch()` file này sau mỗi vòng `run_loop`, kể cả vòng không có tin. Thời gian block của `read_batch` phải ≤ 30s (kiểm tra giá trị hiện tại). Task 9 dùng file này cho liveness probe.

- [ ] **Step 1: Viết test**
  - `test_auth_api.py::test_missing_hash_is_401`: body không có `hash` → 401, không có cookie.
  - `test_auth_api.py::test_expired_auth_date_is_401`: dữ liệu ký đúng nhưng `auth_date = now − 2 ngày` → 401.
  - `test_auth.py::test_bool_field_signed_as_lowercase`: dữ liệu có `{"allows_write_to_pm": True}`, chữ ký tính trên chuỗi `allows_write_to_pm=true` → xác thực OK.
  - `test_product_worker.py::test_redis_down_during_alert_leaves_crawl_message_pending`: monkeypatch `app.alerts.service.enqueue_notification` raise `redis.ConnectionError`, product có watcher và giá ≤ ngưỡng. Gọi `handle_message` phải raise. Sau đó `XPENDING crawl:products workers` = 1, `products.current_price` không đổi.
  - `test_notifier.py::test_loop_touches_heartbeat`: chạy `run_loop` 1 vòng (dùng `stop` event như các test hiện có) với `HEARTBEAT_FILE` trỏ vào `tmp_path` → file tồn tại.
- [ ] **Step 2:** Chạy `.superpowers/sdd/pt.sh tests/test_auth.py tests/test_auth_api.py tests/test_product_worker.py tests/test_notifier.py -q`. Expected: các test mới FAIL. Ngoại lệ: test redis-down của worker có thể đã pass sẵn vì hành vi đó đã đúng; khi đó ghi ruling "test bổ sung độ phủ, không phải lỗi".
- [ ] **Step 3:** Implement. Xóa `record_success` và sửa `tests/test_product_repo.py`.
- [ ] **Step 4:** Chạy toàn bộ suite: `.superpowers/sdd/pt.sh -q -p no:warnings` và ruff. Expected: toàn bộ pass.
- [ ] **Step 5:** Commit `fix: close phase 3 review gaps (401 on missing hash, bool signing, notifier heartbeat, tests)`.

### Task 7: Lỗi nhỏ GĐ3 phía web (5, 7, 8)

**Files:**
- Modify: `web/src/components/WatchPanel.tsx`, `web/src/components/WatchPanel.test.tsx`, `web/src/pages/WatchesPage.tsx`, `web/src/pages/WatchesPage.test.tsx`, `web/src/components/Layout.tsx`
- Create: `web/src/components/Layout.test.tsx`

Hành vi:
- **WatchPanel:**
  - Trạng thái "đã lưu" lưu thành `savedFor: number | null` (id sản phẩm). Key của form có thêm `product.id`.
  - Watch đang tạm dừng → hiện "Theo dõi đang tạm dừng. Lưu lại sẽ bật lại theo dõi." và nút đổi chữ thành "Bật lại & lưu".
- **WatchesPage:** mở "Sửa ngưỡng" luôn điền ngưỡng hiện tại; "Hủy" bỏ giá trị đang gõ.
- **Layout:** đăng xuất lỗi → giữ trạng thái đăng nhập và hiện `role="alert"` "Đăng xuất không thành công, vui lòng thử lại.". Không có unhandled rejection.

- [ ] **Step 1: Viết test**
  - `WatchPanel.test.tsx::'hiện tạm dừng'`: watch có `is_active = false` → thấy câu tạm dừng và nút "Bật lại & lưu".
  - `WatchPanel.test.tsx::'đổi sản phẩm không mang thông báo đã lưu'`: rerender với product khác → không còn "Đã lưu theo dõi.".
  - `WatchesPage.test.tsx::'Hủy bỏ giá đang gõ'`: gõ 1.000, bấm Hủy, mở lại → ô có ngưỡng cũ.
  - `Layout.test.tsx::'đăng xuất lỗi'`: `/api/auth/logout` trả 500 → thấy alert, tên người dùng vẫn hiện.
- [ ] **Step 2:** Chạy `cd web && npx vitest run`. Expected: các test mới FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Chạy `npm test && npm run lint && npm run build`. Expected: pass, 0 cảnh báo.
- [ ] **Step 5:** Commit `fix(web): watch panel paused state, cancel edit reset, logout error`.

### Task 8: Dashboard Grafana "Product tracker" (gitops)

**Files (repo `price-bot-gitops`, nhánh `feat/phase4-polish` tách từ `origin/main`):**
- Create: `charts/price-bot/dashboards/product-tracker.json`, `charts/price-bot/templates/grafana-dashboard.yaml`
- Modify: `charts/price-bot/values.yaml` (`grafanaDashboard: {enabled: true, namespace: monitoring}`), `scripts/check_chart.py` (`check_phase4_dashboard`), `README.md`

**Interfaces:**
- Produces: ConfigMap `price-bot-grafana-dashboard`, đặt `metadata.namespace: {{ .Values.grafanaDashboard.namespace }}`, nhãn `grafana_dashboard: "1"`, data `product-tracker.json: {{ .Files.Get "dashboards/product-tracker.json" | indent 4 }}`.

Dashboard:
- `uid` là `price-bot-product-tracker`, title "Product tracker".
- Biến `datasource` kiểu `prometheus`. Mọi panel dùng `${datasource}`.

Các panel (timeseries hoặc stat):

| # | Panel | Truy vấn |
|---|---|---|
| 1 | Cào giá theo sàn/kết quả | `sum by (shop, result) (rate(product_crawl_total[15m]))` |
| 2 | Thời gian cào p95 theo sàn | `histogram_quantile(0.95, sum by (le, shop) (rate(product_crawl_duration_seconds_bucket[15m])))` |
| 3 | Tỉ lệ lỗi theo sàn (6h) | `product_shop_failed / clamp_min(product_shop_checked, 1)` |
| 4 | Hàng đợi crawl | `crawl_queue_lag` |
| 5 | Số pod worker | `kube_deployment_status_replicas{namespace="price-bot", deployment="price-bot-product-worker"}` |
| 6 | Scheduler: phút từ lần chạy cuối | `(time() - product_scheduler_last_run_timestamp_seconds) / 60` |
| 7 | Scheduler: job đã đẩy | `product_scheduler_enqueued` |
| 8 | Thông báo Telegram theo kết quả | `sum by (result) (increase(notifications_sent_total[1h]))` |
| 9 | API request/giây theo status | `sum by (status) (rate(http_requests_total[5m]))` |
| 10 | API p95 | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[5m])))` |
| 11 | Lệnh bot theo giờ | `sum by (command) (increase(pricebot_commands_total[1h]))` |

- [ ] **Step 1: Viết `check_phase4_dashboard(expect)` trong `check_chart.py`**

Hàm kiểm tra các điều sau:
- Với `grafanaDashboard.enabled=true`, chart render ra ConfigMap đó ở namespace `monitoring`, nhãn `grafana_dashboard == "1"`.
- JSON parse được, có `uid` như trên, ≥ 10 panel.
- Mọi `targets[].expr` chỉ dùng các tên metric trong danh sách cho phép (11 tên ở bảng trên cùng hậu tố `_bucket`).
- Mọi `datasource.uid` là `${datasource}`.
- Với `enabled=false` thì không render ConfigMap.
- [ ] **Step 2:** Chạy `PYTHONIOENCODING=utf-8 python scripts/check_chart.py`. Expected: FAIL (thiếu ConfigMap).
- [ ] **Step 3:** Viết JSON và template.
- [ ] **Step 4:** Chạy lại lệnh ở Step 2 (expected `OK`) và kubeconform qua docker (expected 0 invalid).
- [ ] **Step 5:** Commit `feat: add Grafana "Product tracker" dashboard`.

### Task 9: HPA cho API, env cho bot, liveness probe cho notifier (gitops)

**Files (gitops):**
- Create: `charts/price-bot/templates/api-hpa.yaml`
- Modify: `templates/api.yaml` (bỏ `replicas` khi `api.hpa.enabled`), `templates/bot-deployment.yaml` (thêm `env`: `price-bot.queueEnv` và `PUBLIC_BASE_URL`), `templates/notifier.yaml` (livenessProbe), `values.yaml` (`api.hpa: {enabled: false, minReplicas: 1, maxReplicas: 3, cpuUtilization: 70}`), `scripts/check_chart.py` (`check_phase4_runtime`), `README.md` (mục "HPA cho API" có lệnh cài metrics-server trên kubeadm bằng `--kubelet-insecure-tls`; mục "Lệnh bot theo dõi giá")

Liveness probe của notifier:
- `exec` với lệnh `["sh", "-c", "test -n \"$(find /tmp/notifier-alive -mmin -2 2>/dev/null)\""]`.
- `initialDelaySeconds: 60`, `periodSeconds: 30`, `failureThreshold: 3`.

- [ ] **Step 1: Viết `check_phase4_runtime(expect)`**

Hàm kiểm tra:
- **HPA tắt:** không có `HorizontalPodAutoscaler`, và Deployment `api` có `replicas`.
- **HPA bật:** có HPA `autoscaling/v2` trỏ tới `price-bot-api`, min 1, max 3, CPU 70; Deployment `api` **không** có `replicas`.
- **Bot:** container có env `REDIS_QUEUE_URL` và `PUBLIC_BASE_URL`.
- **Notifier** (khi `notifier.enabled=true`): có `livenessProbe.exec`, lệnh chứa `/tmp/notifier-alive`.
- [ ] **Step 2:** Chạy `PYTHONIOENCODING=utf-8 python scripts/check_chart.py`. Expected: FAIL.
- [ ] **Step 3:** Implement các thay đổi template và values ở trên.
- [ ] **Step 4:** Chạy `check_chart.py` (expected `OK`) và kubeconform (expected 0 invalid).
- [ ] **Step 5:** Commit `feat: optional API HPA, bot queue env, notifier liveness probe`.
