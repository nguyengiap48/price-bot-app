# Thiết kế: Theo dõi giá & săn deal Shopee qua "máy đọc" (extension Chrome)

- Ngày: 2026-12-17
- Trạng thái: Bản nháp, chờ chủ dự án duyệt
- Repo liên quan: `price-bot-app` (mã nguồn + thư mục `extension/` mới), `price-bot-gitops` (chart)
- Spec gốc: `2026-12-09-product-price-tracker-design.md` (giai đoạn 1–4 đã xong). Spec này **thay đổi 2 mục "Không làm"** của spec gốc: Shopee và extension trình duyệt nay nằm trong phạm vi, theo đúng cách mô tả dưới đây.

## 1. Mục đích & lý do

Người dùng bot (bất kỳ ai) muốn:
1. **Theo dõi món Shopee cụ thể**: dán link (`/watch` hoặc trên web), đặt ngưỡng. Bot báo khi **giá sau voucher tốt nhất đang có** chạm ngưỡng.
2. **Săn deal**: đăng ký từ khóa, bot tự tìm hàng giảm sâu (và flash sale) rồi báo.

Shopee chặn mọi truy cập tự động: API không đăng nhập trả 403 (`error 90309999`), và trình duyệt tự động (Playwright) không đăng nhập được. Chủ dự án không làm Shopee Affiliate. **Lách cơ chế chống bot bị loại hẳn** (xem 2.3).

Cách được chọn: một **"máy đọc" (agent)**, tức một máy luôn bật, chạy Chrome thật đã đăng nhập tài khoản Shopee phụ, cài extension của dự án. Extension mở trang Shopee **như một người dùng bình thường**, ở nhịp chậm, đọc dữ liệu chính trang đó tải về, rồi gửi về API của hệ thống. Toàn bộ phần còn lại (DB, cảnh báo, Telegram, web, Grafana) dùng lại.

### 1.1 Bằng chứng từ thử nghiệm (2026-12-17)

Chrome thật đã đăng nhập, mở trang sản phẩm: trang tự gọi `GET /api/v4/pdp/get_pc` và nhận về `data` gồm:
- `item.price`: giá shop (ví dụ 144.000₫). `item.price_before_discount`: giá gốc (200.000₫). `item.models[]` gồm giá từng phân loại.
- `product_price.price.single_value`: **giá sau voucher do Shopee tự tính** (139.000₫), `has_final_price: true`, `final_price_info.hint_text: "Giá Sau Voucher"`.
- `product_price.final_price_info.final_price_vouchers`: `{platform_voucher, shop_voucher{voucher_code, voucher_discount}, ads_voucher}` cho biết voucher nào được áp.
- `shop_vouchers[]` (min_spend, mức giảm, % đã dùng, thời hạn), `flash_sale`, `deep_discount`.
- **Đơn vị tiền trong API là ×100.000** (13900000000 → 139.000₫).
- Trang tìm kiếm có link sản phẩm dạng `…-i.<shopid>.<itemid>`. Trang flash sale chưa được khảo sát.

## 2. Mục tiêu, không làm, điều cấm kỵ

### 2.1 Mục tiêu
- Shopee trở thành sàn thứ 5. Dán link Shopee ở web và `/watch` dùng được. Trang sản phẩm có lịch sử giá, nhãn giá, và theo dõi/cảnh báo như 4 sàn kia.
- Giá được lưu và so ngưỡng là **giá sau voucher** (theo tài khoản Shopee của máy đọc, tức voucher công khai). Kèm giá shop trước voucher và voucher đã áp.
- Săn deal: lệnh bot `/deal`, `/deals`, `/undeal`. Máy đọc quét theo từ khóa và flash sale, bot gửi tin gộp.
- Extension MV3 trong `price-bot-app/extension/`, cài kiểu "unpacked" trên máy đọc. **Chỉ một máy đọc.**
- Quan sát được: Grafana biết máy đọc online/offline, đang bị captcha, đã dùng bao nhiêu trang trong ngày. Có cảnh báo khi offline.

### 2.2 Không làm
- Nhiều máy đọc, phát hành extension cho người dùng cuối, Chrome Web Store.
- Shopee Affiliate. Lazada.
- **Săn mã giảm giá của sàn** (trang "mã giảm giá"/voucher hub) dưới dạng tin riêng. Cần một lần khảo sát riêng, để giai đoạn sau. Voucher vẫn xuất hiện trong tin báo giá qua "giá sau voucher".
- Chọn phân loại (màu/size) khi theo dõi Shopee: v1 theo dõi giá Shopee hiển thị mặc định cho sản phẩm (`final_price_info.model_id`).

### 2.3 Điều cấm kỵ (chạy được vẫn coi là hỏng)
- **Lách cơ chế chống bot dưới mọi hình thức**: giả dấu vân tay trình duyệt, giả hoặc tự ký header request, dịch ngược mã của Shopee, dịch vụ giải captcha, chạy Chrome tự động hóa (Playwright/Puppeteer/CDP) để lấy dữ liệu Shopee.
- Extension **tự gọi API Shopee** hoặc **sửa request** của trang. Extension chỉ mở trang và **đọc** dữ liệu trang tự tải.
- Vượt ngân sách trang/ngày hoặc mở trang nhanh hơn nhịp tối thiểu (mục 6.3).
- Gặp captcha hoặc mất đăng nhập mà vẫn chạy tiếp. Phải dừng ngay, báo admin, chờ người thật xử lý.
- Máy đọc offline làm sản phẩm Shopee bị đánh `broken`/`unavailable`, hoặc làm người dùng nhận tin lỗi hàng loạt.
- Ảnh hưởng 4 sàn hiện có, hoặc worker/scheduler hiện tại.
- Secret (token máy đọc, mật khẩu Shopee) nằm trong Git.

## 3. Ràng buộc từ hệ thống hiện có
- Bảng `products(shop, external_id, variant_id, …, next_check_at)` và `product_prices`. Scheduler chọn sản phẩm đến hạn qua `claim_due_products` (lease 1 giờ, `FOR UPDATE SKIP LOCKED`) rồi XADD vào `crawl:products`. Worker gọi `adapter.fetch` rồi `record_crawl_success` / `record_crawl_failure` (`app/alerts/service.py`), hai hàm này ghi giá, xét watch và đẩy tin trong một transaction.
- Adapter đăng ký trong `app/shops/__init__.py` (`ADAPTERS`). `SHOP_NAMES` nằm trong `app/alerts/messages.py`.
- API FastAPI sau Ingress `pricebot.local` (`/api` → api). Máy đọc gọi API qua đúng host này. Máy đọc phải phân giải được `pricebot.local` và vào được NodePort (cùng mạng LAN với VM).
- Đã có `ADMIN_CHAT_ID` (config) để nhắn admin. Đã có Pushgateway (scheduler đẩy metric), PrometheusRule trong `monitoring.yaml`, và dashboard "Product tracker".
- Migration dùng Alembic (`migrations/versions/0004_…`), chỉ thêm, không phá, để bản code cũ vẫn chạy trong lúc rollout.

## 4. Các phương án đã cân nhắc
- **A. Shopee Affiliate Open API**: chính thức, ổn định, 24/7. Bị loại vì chủ dự án không làm Affiliate, và nhiều khả năng API không có giá sau voucher.
- **B. Trình duyệt tự động đăng nhập trên server**: thử nghiệm cho thấy Shopee chặn ngay từ khâu đăng nhập. Muốn chạy phải lách chống bot. **Bị loại** (2.3).
- **C. Extension trên Chrome của từng người dùng**: giá sau voucher theo từng người. Bị loại vì mọi người dùng phải cài, và chỉ chạy khi máy họ bật.
- **D. Một máy đọc luôn bật với extension (đã chọn)**: không lách gì, chạy gần 24/7, người dùng không phải cài gì. Đổi lại: phụ thuộc một máy và một tài khoản Shopee phụ, số trang mỗi ngày có hạn, voucher là loại công khai.

## 5. Kiến trúc

```
 Máy đọc (Windows, Chrome thật, đăng nhập Shopee phụ)
   extension MV3 ── HTTPS/HTTP ──► Ingress pricebot.local /api/agent/*  (Bearer AGENT_TOKEN)
     │  mở trang shopee.vn trong 1 tab riêng                       │
     │  đọc JSON trang tự tải (get_pc, search, flash sale)          ▼
     └──────────────────────────────────────────────── api (FastAPI) ── Postgres
                                                           │  record_crawl_success → watches → notifier (đã có)
                                                           └─ deal matching → tin Telegram
 scheduler (CronJob, đã có): bỏ qua shop='shopee'; đẩy metric máy đọc lên Pushgateway
```

**Mô hình kéo (pull):** máy đọc hỏi API "có việc gì không", làm từng việc một, rồi nộp kết quả. Server không đẩy việc cho máy đọc. Việc Shopee **không đi qua Redis stream**; lịch được giữ bằng cột/bảng trong Postgres với cùng kiểu lease như `claim_due_products`.

## 6. Thiết kế chi tiết

### 6.1 Adapter Shopee (server)
- `app/shops/shopee.py`: `ShopeeAdapter`, `shop = "shopee"`, hosts `shopee.vn`, `www.shopee.vn`.
- `parse_url` nhận `https://shopee.vn/<slug>-i.<shopid>.<itemid>` và `https://shopee.vn/product/<shopid>/<itemid>`, bỏ query. `external_id = "<shopid>.<itemid>"`, `variant_id = ""`, `canonical_url = https://shopee.vn/product/<shopid>/<itemid>`.
- Link rút gọn `s.shopee.vn/…`: server thử mở theo redirect (giống `ti.ki`) bằng HTTP client hiện có. Nếu bị chặn hoặc không ra link sản phẩm, trả lời "Hãy mở link trong trình duyệt rồi gửi link đầy đủ". *(Người xây kiểm chứng; không được làm gì hơn một lần GET theo redirect.)*
- Adapter có thuộc tính `agent_only = True`. `fetch` ném lỗi lập trình nếu bị gọi. Scheduler và worker không bao giờ chạm sản phẩm `agent_only`.
- `SHOP_NAMES["shopee"] = "Shopee"`. Web: thêm Shopee vào danh sách sàn hỗ trợ.

### 6.2 Dữ liệu (migration 0004)
- `products`: thêm `pre_voucher_price BIGINT NULL` (giá shop trước voucher) và `voucher_info JSONB NULL` (ví dụ `{"shop_voucher":{"code":"NV9S3432","discount":5000},"platform_voucher":null}`).
- `product_prices`: thêm `pre_voucher_price BIGINT NULL`.
- Với Shopee, `price`/`current_price` = **giá sau voucher**. `list_price` = `price_before_discount` (qua `normalize_list_price` như cũ). Nhãn giá, top-drops và ngưỡng đều dùng `price`. Sàn khác: 2 cột mới để NULL.
- `agent_heartbeats(id SMALLINT PK DEFAULT 1, last_seen_at, status, version, pages_today, pages_day DATE, detail TEXT)`: một dòng duy nhất.
- `deal_subscriptions(id, chat_id → users, keyword TEXT, keyword_norm TEXT, min_discount_percent INT DEFAULT 40, max_price BIGINT NULL, is_active, created_at)`. Tối đa **5** đăng ký đang bật mỗi người.
- `deal_scans(target TEXT PK, kind TEXT CHECK IN ('search','flash_sale'), next_scan_at, last_scanned_at)`. `target` là `keyword_norm` hoặc `'__flash_sale__'`. Dòng được tạo hoặc xóa theo các đăng ký đang bật.
- `deal_alerts_sent(subscription_id, item_key TEXT, price BIGINT, sent_at, PRIMARY KEY(subscription_id, item_key))`: chống báo lặp.

### 6.3 Lịch & ngân sách trang
- Cấu hình (env của api, mặc định): `SHOPEE_DAILY_PAGE_BUDGET=400`, `SHOPEE_MIN_PAGE_GAP_SECONDS=20`, `SHOPEE_WATCH_INTERVAL=3h`, `SHOPEE_SEARCH_INTERVAL=6h`, `SHOPEE_FLASH_SALE_INTERVAL=2h`.
- Ưu tiên khi máy đọc xin việc: (1) sản phẩm Shopee **có watch đang bật** đến hạn, (2) flash sale đến hạn, (3) từ khóa đến hạn, (4) sản phẩm Shopee chỉ được xem trên web (không watch), với nhịp thưa như `next_check_at` hiện tại.
- Deal được dành tối thiểu 20% ngân sách ngày. Nếu `số watch × 24h / interval` vượt 80% ngân sách, interval của watch tự giãn ra cho vừa, và Grafana hiển thị interval thực tế.
- Ngân sách và nhịp tối thiểu được **server** kiểm (đếm theo ngày giờ VN từ heartbeat và kết quả nộp về). Extension cũng tự giới hạn. Server từ chối giao việc khi đã hết ngân sách.
- Sản phẩm Shopee mới thêm (web hoặc `/watch`) **không** XADD vào `crawl:products`. Thay vào đó đặt `next_check_at = now` để được ưu tiên ở lần xin việc kế tiếp. Scheduler và worker bỏ qua mọi sản phẩm `agent_only`.
- **Giới hạn watch Shopee:** mỗi người tối đa **5** watch Shopee đang bật (ngoài `WATCH_LIMIT` chung). Khi interval watch đã giãn tới **12 giờ**, server từ chối watch Shopee **mới** (web 409, bot báo "Shopee đang quá tải, thử lại sau"). Watch đang có vẫn chạy.
- **Giới hạn deal:** mỗi lần quét từ khóa chỉ đọc **trang kết quả đầu tiên**, sắp xếp mặc định của Shopee (liên quan). Tối đa **30 từ khóa khác nhau** trên toàn hệ thống. Từ khóa mới vượt mức thì `/deal` từ chối, còn từ khóa trùng với từ khóa đã có thì vẫn nhận. Nếu phần ngân sách deal không đủ cho interval 6 giờ, interval từ khóa giãn đều cho vừa. Flash sale luôn được giữ nhịp 2 giờ.

### 6.4 API cho máy đọc (`/api/agent/*`)
Xác thực bằng `Authorization: Bearer <AGENT_TOKEN>`, so sánh constant-time. `AGENT_TOKEN` để trống thì mọi route trả 404 (tính năng tắt).
- `POST /api/agent/heartbeat` `{version, status: "ok"|"needs_login"|"captcha"|"paused", detail?}` → `{min_page_gap_seconds, pages_left_today}`. Khi status chuyển sang `needs_login` hoặc `captcha`, server nhắn `ADMIN_CHAT_ID` **một lần** cho mỗi lần chuyển.
- `POST /api/agent/jobs/claim` → `{job: null}` hoặc `{job: {id, kind: "product"|"search"|"flash_sale", url, product_id?, target?}}`. Server lấy lease (1 giờ) trong transaction. Job id là chuỗi do server ký (HMAC với `AGENT_TOKEN`), mã hóa kind + id + thời điểm claim. Server không giữ bảng job.
- `POST /api/agent/jobs/result` `{job_id, ok: true, data}` hoặc `{job_id, ok: false, error: "not_found"|"parse_error"|"needs_login"|"captcha"}`.
  - product + ok: map `data` thành `ProductSnapshot` (thêm `pre_voucher_price` và `voucher_info`), rồi gọi `record_crawl_success`. Cảnh báo watch chạy như 4 sàn kia.
  - product + `not_found`/`parse_error`: gọi `record_crawl_failure` như cũ.
  - `needs_login`/`captcha`: **không** tính lỗi cho sản phẩm. Trả lease (đặt `next_check_at` = now), cập nhật heartbeat, báo admin.
  - search/flash_sale + ok: `data.items[]` → khớp deal (6.6), cập nhật `deal_scans`.
- Payload bị giới hạn kích thước (≤ 256 KB). Extension gửi bản đã rút gọn, chỉ các trường cần, không gửi nguyên JSON của Shopee.

### 6.5 Extension (`extension/`, Manifest V3, TypeScript)
- **Cấu hình** (trang Options): API base URL, AGENT_TOKEN (lưu `chrome.storage.local`), nút Tạm dừng/Tiếp tục. Popup hiện trạng thái, số trang hôm nay và lỗi gần nhất.
- **Vòng lặp:** `chrome.alarms` mỗi phút gọi heartbeat. Nếu đang `ok`, đã qua `min_page_gap` và còn ngân sách thì xin 1 việc. Mỗi lúc chỉ làm một việc.
- **Làm việc:** mở hoặc dùng lại **một tab riêng** (ghim, trong cửa sổ riêng) và điều hướng tới `url` của job. Content script chạy ở `world: "MAIN"` trên `shopee.vn` **quan sát chỉ-đọc** response của chính trang (bọc `fetch`/`XMLHttpRequest` để clone body response, không đổi request):
  - product: response `/api/v4/pdp/get_pc` khớp `item_id` của job.
  - search: response tìm kiếm của trang. Nếu không bắt được thì đọc link `-i.<shopid>.<itemid>` và giá trên DOM.
  - flash_sale: response trang flash sale. *(Endpoint cụ thể do người xây xác định khi làm; khảo sát chưa có.)*
  - Chờ tối đa 30 giây. Hết giờ thì nộp `parse_error`.
- **Nhận diện chặn:** URL chứa `/verify/` hoặc `/buyer/login`, hoặc response có `error 90309999`, thì nộp `captcha`/`needs_login`, chuyển trạng thái sang dừng và **không xin việc nữa** cho đến khi admin bấm "Tiếp tục" trong popup (sau khi tự giải captcha hoặc đăng nhập lại trên chính Chrome đó).
- **Map dữ liệu product** (đơn vị ÷100.000; làm ở extension, server kiểm lại kiểu và khoảng giá):
  - `title` = `item.title`
  - `price` = `product_price.price.single_value`, hoặc `range_min` nếu `single_value` = -1
  - `pre_voucher_price` = `item.price` (hoặc `item.price_min`)
  - `list_price` = `item.price_before_discount`
  - `in_stock` = theo tồn kho hoặc cờ hết hàng của item (người xây xác định trường)
  - `image_url` = `https://down-vn.img.susercontent.com/file/<item.image>`
  - `voucher_info` = rút từ `final_price_vouchers`
- **Build:** esbuild, test bằng Vitest với fixture JSON thật (lưu trong `extension/test/fixtures/`, đã xóa thông tin tài khoản). CI có thêm job lint + test + build và đính file zip làm artifact. Không phát hành.

### 6.6 Săn deal
- Lệnh:
  - `/deal <từ khóa> [giảm ≥N%] [giá ≤X]`, ví dụ `/deal tai nghe bluetooth 50% 300k`. Mặc định giảm ≥40%, không giới hạn giá. Dùng `parse_price_arg` hiện có cho giá.
  - `/deals`: danh sách.
  - `/undeal <id>`.
  - Tối đa 5 đăng ký đang bật mỗi người. Từ khóa dài 2–60 ký tự. `keyword_norm` = chữ thường, gộp khoảng trắng.
- Mỗi lần quét, một item **khớp** một đăng ký khi:
  - tên chứa mọi từ của từ khóa (so không dấu);
  - `discount_percent` ≥ `min_discount_percent`, trong đó `discount_percent` = `(price_before_discount − price) / price_before_discount`, `price_before_discount` hợp lệ theo `normalize_list_price`;
  - `price` ≤ `max_price` nếu có đặt.
- Item flash sale được khớp với **mọi** đăng ký theo cùng luật.
- Chống lặp: không báo lại cùng item cho cùng đăng ký, trừ khi giá giảm thêm ≥5% so với lần báo trước. Bản ghi cũ hơn 7 ngày được bỏ qua.
- Mỗi lần quét, mỗi đăng ký nhận **tối đa 1 tin**, chứa tối đa 5 item giảm sâu nhất. Mỗi item gồm tên, giá, % giảm, link, và nhãn "⚡ Flash sale" nếu có. Tin gửi qua notifier hiện có (outbox), không gửi trực tiếp từ api.
- Giá trong tin deal là **giá hiển thị trên trang tìm kiếm hoặc flash sale (chưa trừ voucher)** và tin ghi rõ điều đó. Để biết giá sau voucher, người dùng bấm `/watch`.

### 6.7 Hiển thị
- Tin cảnh báo giá Shopee có thêm dòng: `Giá sau voucher (voucher công khai): X — đã áp mã shop NV9S3432 (−5.000 đ)` và `Giá shop: Y`.
- Trang sản phẩm web (Shopee): giá chính ghi "Giá sau voucher", kèm giá shop và voucher. Nếu `last_checked_at` cũ hơn 2× interval: "Máy đọc Shopee đang tạm gián đoạn — giá có thể chưa mới".
- `/help` và web thêm Shopee cùng các lệnh `/deal*`.

### 6.8 Quan sát & vận hành
- Scheduler (mỗi lần chạy) đọc `agent_heartbeats` và đẩy lên Pushgateway: `shopee_agent_last_seen_timestamp_seconds`, `shopee_agent_status{status}` (1/0), `shopee_agent_pages_today`, `shopee_watch_interval_seconds` (interval thực tế).
- API đếm kết quả qua `product_crawl_total{shop="shopee",result}` đã có, và thêm `deal_scan_total{kind,result}`, `deal_alerts_total`.
- Dashboard "Product tracker" thêm hàng "Shopee agent". PrometheusRule thêm `ShopeeAgentOffline` (không heartbeat > 30 phút) và `ShopeeAgentBlocked` (status captcha/needs_login > 10 phút).
- Gitops: Secret của app (tên lấy từ `.Values.secretName`) thêm key `AGENT_TOKEN`, tạo ngoài Git như các secret khác, và chỉ mount vào api. `values.yaml` thêm khối `shopee:` cho các biến ở 6.3. Không có image hay workload mới.
- README: hướng dẫn dựng máy đọc (cài extension unpacked, nhập URL và token, đăng nhập Shopee phụ, cài Windows không ngủ, Chrome tự mở khi khởi động).

## 7. Lỗi & giới hạn chấp nhận
- Máy đọc tắt: giá Shopee đứng yên, không ai nhận tin lỗi, Grafana báo động. Khi máy bật lại, các việc quá hạn được làm dần trong ngân sách.
- Giá sau voucher theo tài khoản phụ có thể khác giá người dùng thấy, do voucher riêng, ngân hàng hay Xu. Mọi chỗ hiển thị đều ghi "voucher công khai".
- Shopee đổi cấu trúc JSON: extension nộp `parse_error`, và alert `ProductShopFailing` hiện có (theo shop) sẽ bắt được.
- Tài khoản phụ bị khóa: admin nhận tin `needs_login`, phải thay tài khoản. Hệ thống chỉ dừng phần Shopee.

## 8. Chia giai đoạn
- **5a: theo dõi Shopee.** Adapter, migration, API máy đọc (heartbeat/claim/result cho product), extension (product), hiển thị, metric/alert, README. Giao được độc lập.
- **5b: săn deal.** Bảng deal (migration riêng `0005`), lệnh bot, job search/flash_sale, khớp và chống lặp, tin gộp, panel. Cần một lần khảo sát nhỏ trang flash sale và trang tìm kiếm trước khi viết plan.
- **Plan đầu tiên chỉ gồm 5a.** API máy đọc thiết kế `kind` mở rộng được, nhưng 5a chỉ cài `product`. Bảng deal chưa tạo ở 5a.
- **Dữ liệu mẫu (fixture):** chỉ Chrome đã đăng nhập mới lấy được JSON thật của Shopee. Task đầu tiên của 5a là thu fixture `get_pc` (2–3 sản phẩm, gồm một món có voucher shop và một món hết hàng nếu tìm được). Fixture thu trên Chrome của chủ dự án, qua Claude in Chrome, khi chủ dự án có mặt: chỉ đọc response trang tự tải, xóa thông tin tài khoản trước khi lưu. Task này cũng kiểm chứng link `https://shopee.vn/product/<shopid>/<itemid>` mở đúng trang và có gọi `get_pc`. Các task parser của extension chờ task này xong.

## 9. Để lại cho người xây
- Tên trường tồn kho trong `get_pc`. Endpoint của trang tìm kiếm và flash sale mà extension quan sát.
- Cách bọc fetch/XHR chỉ-đọc trong MAIN world, và cách đưa dữ liệu về service worker.
- Cấu trúc thư mục extension, cách đóng gói, và job CI.
- Chi tiết thuật toán giãn interval, miễn là giữ đúng 6.3.

## 10. Các quyết định của người thiết kế (chủ dự án chưa nói, cần soát)
1. Ngân sách 400 trang/ngày, cách nhau ≥20 giây, watch 3 giờ, từ khóa 6 giờ, flash sale 2 giờ.
2. Giá chính của Shopee = giá sau voucher. Giá shop lưu thêm.
3. Theo dõi giá mặc định của sản phẩm, chưa chọn phân loại.
4. Mặc định deal giảm ≥40%, tối đa 5 đăng ký mỗi người, mỗi lần quét 1 tin gồm tối đa 5 item.
5. Tin deal dùng giá chưa trừ voucher.
6. Săn mã giảm giá của sàn để giai đoạn sau.
7. Một máy đọc duy nhất, token tĩnh trong Secret.
8. Mỗi người tối đa 5 watch Shopee. Interval giãn tới 12 giờ thì ngừng nhận watch Shopee mới.
9. Deal: 1 trang kết quả mỗi lần quét, tối đa 30 từ khóa trên toàn hệ thống, interval từ khóa giãn khi thiếu ngân sách.
10. Plan đầu chỉ làm 5a. Fixture thu bằng Claude in Chrome trên Chrome của chủ dự án.
