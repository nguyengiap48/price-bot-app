# Thiết kế: Website theo dõi giá sản phẩm online (mở rộng Price Bot)

- Ngày: 2026-12-09
- Trạng thái: Chờ chủ dự án duyệt (đã qua review người xây)
- Repo liên quan: `price-bot-app` (mã nguồn), `price-bot-gitops` (Helm chart + ArgoCD)

## 1. Mục đích & lý do

Hiện tại Price Bot là bot Telegram theo dõi giá vàng/BTC và săn tin công nghệ/việc làm, chạy trên K8s theo GitOps (ArgoCD, Prometheus, backup S3). Chủ dự án muốn phát triển nó thành **một website có giá trị thật cho người dùng**, đồng thời dùng nó làm **bài tập học DevOps sâu hơn**.

Hướng được chọn: **website theo dõi giá sản phẩm trên các cửa hàng/sàn online**. Người dùng dán link sản phẩm → xem lịch sử giá, giá thấp nhất từng có, nhận biết "sale ảo" → đặt mức giá mong muốn → bot Telegram báo khi giá chạm mức.

Hai tiêu chí cùng quan trọng khi ra quyết định:
1. Người dùng thật thấy hữu ích (mua đồ online, săn sale 11/11, Tết…).
2. Mỗi phần mới phải dạy thêm một mảng DevOps thật (hàng đợi, autoscaling, migration, nhiều image, ingress, observability…).

## 2. Mục tiêu, không làm, và điều cấm kỵ

### Mục tiêu (MVP)
- Website (React) với:
  - Ô dán link sản phẩm → trang sản phẩm: giá hiện tại, giá niêm yết/giá gốc, biểu đồ lịch sử, giá thấp nhất/cao nhất 30 & 90 ngày, nhãn đánh giá giá.
  - Đăng nhập bằng Telegram; danh sách sản phẩm đang theo dõi; đặt/sửa/tạm dừng/xóa cảnh báo giá.
  - Trang thị trường: giá vàng SJC/DOJI/thế giới, BTC kèm biểu đồ (dùng dữ liệu `price_history` đã có).
- Cảnh báo gửi qua bot Telegram hiện có.
- Sàn hỗ trợ đợt đầu: **Tiki**, **CellphoneS**, **FPT Shop**, **Thế Giới Di Động**.
- Bot Telegram và crawler vàng/BTC hiện tại tiếp tục chạy bình thường suốt quá trình.

### Không làm (trong phạm vi này)
- Shopee, Lazada (chống bot quá mạnh) — để sau.
- Kênh thông báo ngoài Telegram (email, web push).
- App mobile, extension trình duyệt, affiliate/kiếm tiền, thanh toán.
- Tách repo mới hay viết lại bot.

### Điều cấm kỵ (dù chạy được vẫn coi là hỏng)
- Làm hỏng người dùng bot hiện tại (mất cảnh báo `/track`, `/hunt`, mất `price_history`).
- Spam các sàn: phải giới hạn tần suất theo từng domain; một sản phẩm chỉ cào một lần dù nhiều người theo dõi.
- Spam người dùng: một cảnh báo không được bắn lặp lại liên tục khi giá đứng yên dưới ngưỡng.
- Đưa secret vào Git.
- Mất job trong hàng đợi một cách âm thầm (xem mục 6.3 về Redis).

## 3. Ràng buộc từ hệ thống hiện có

- Một Docker image Python (`ghcr.io/<owner>/price-bot-app`), nhiều tiến trình khác lệnh chạy (`app.main` bot, `app.worker` crawler CronJob).
- Schema DB đang được tạo bằng `SCHEMA_SQL` chạy mỗi lần khởi động trong `app/db.py`.
- Redis hiện tại: 1 Deployment, `--maxmemory 96mb --maxmemory-policy allkeys-lru`, **không có persistence** — dùng tốt cho cache, **không an toàn để làm hàng đợi**.
- CI (`.github/workflows/ci.yaml`) build 1 image rồi `sed -i "s|tag:.*|..."` trên `values.yaml` của repo gitops — lệnh sed này sẽ ghi đè **mọi** dòng `tag:` nên sẽ hỏng khi có thêm image thứ hai.
- Helm chart chưa có Ingress; cụm có Ingress-NGINX (NodePort), domain nội bộ `*.local`. Giai đoạn 5 (đã lên kế hoạch) chuyển lên VPS có domain thật + cert-manager.
- Cụm cài bằng kubeadm: **chưa chắc có metrics-server** (HPA theo CPU cần nó).
- **Telegram Login Widget chỉ hoạt động trên domain đã đăng ký với BotFather (`/setdomain`)** — không chạy được trên `*.local`. Xem mục 6.6.
- Postgres PVC 2Gi, backup `pg_dump` hằng đêm lên MinIO — bảng mới tự động nằm trong backup.

## 4. Các phương án đã cân nhắc

### 4.1 Gộp vào hệ thống hiện tại hay làm sản phẩm mới
- **Gộp chung (đã chọn):** tái dùng toàn bộ hạ tầng/CI/ArgoCD, người dùng bot cũ dùng tiếp; học được bài "nâng cấp hệ thống đang chạy mà không làm hỏng" (migration, rollout dần). Đổi lại code lớn hơn, schema phải mở rộng.
- Làm sản phẩm mới: schema sạch nhưng phải dựng lại chart/CI, hai hệ thống song song.

### 4.2 Kiến trúc giao diện
- A. FastAPI render HTML (Jinja2 + HTMX): nhanh ra bản dùng thử, toàn Python, ít bài học DevOps.
- **B. SPA React riêng + FastAPI chỉ trả JSON (đã chọn):** 2 image, ingress chia đường, CI 2 pipeline, ràng buộc tương thích API ↔ frontend, giao diện mượt hơn. Tốn công hơn.
- Framework frontend: **React** (chủ dự án chọn).

### 4.3 Hàng đợi (quyết định của người thiết kế)
- **Redis Streams (chọn):** Redis đã có sẵn trong stack, có consumer group + cơ chế pending/claim, KEDA scale được theo nó.
- RabbitMQ/NATS: mạnh hơn nhưng thêm một hệ thống cần vận hành ở giai đoạn chưa cần.

## 5. Kiến trúc tổng thể

```
                   Ingress (pricebot.<domain>)
                   ├── /api/*  → Service api  (FastAPI, Deployment)
                   └── /*      → Service web  (nginx + React build, Deployment)

 api ──(đọc/ghi)── Postgres ──── backup CronJob → MinIO (đã có)
  │  └─ đọc cache ─ redis (cache, LRU, đã có)
  └─ XADD ưu tiên ─┐
                   ▼
 scheduler (CronJob) ── XADD ──► redis-queue (MỚI: AOF, noeviction, PVC)
                                   │ stream crawl:products
                                   ▼
                      product-worker (Deployment, KEDA 0..N)
                         ├─ ghi product_prices / products (Postgres)
                         └─ XADD notify:telegram ─► notifier (Deployment)
                                                       └─ Telegram Bot API

 bot (app.main, giữ nguyên + lệnh mới tùy chọn)
 crawler vàng/BTC (app.worker CronJob, giữ nguyên)
```

Tất cả tiến trình Python dùng chung một image, khác lệnh chạy:

| Module | Loại K8s | Vai trò |
|---|---|---|
| `app.main` | Deployment (Recreate) | Bot Telegram (giữ nguyên) |
| `app.worker` | CronJob */10 | Crawler vàng/BTC + săn tin (giữ nguyên) |
| `app.api` | Deployment | FastAPI REST cho web |
| `app.scheduler` | CronJob */5 | Chọn sản phẩm đến hạn cào, đẩy vào hàng đợi |
| `app.product_worker` | Deployment + KEDA ScaledObject | Cào sản phẩm theo hàng đợi, ghi giá, xét cảnh báo |
| `app.notifier` | Deployment | Gửi tin Telegram từ hàng đợi, có giới hạn tốc độ |
| `app.migrate` (hoặc `alembic upgrade head`) | Job, ArgoCD PreSync hook | Chạy migration trước khi các thành phần khác cập nhật |

Frontend: thư mục `web/` trong cùng repo `price-bot-app` (monorepo), image riêng `ghcr.io/<owner>/price-bot-web`.

## 6. Chi tiết thiết kế

### 6.1 Dữ liệu (Postgres)

Bảng hiện có giữ nguyên: `users`, `price_rules`, `keyword_rules`, `price_history`.

Thay đổi/bổ sung:

- `users` — thêm cột: `first_name TEXT`, `photo_url TEXT`, `last_login_at TIMESTAMPTZ`, `can_receive_messages BOOLEAN DEFAULT TRUE`. `chat_id` của chat riêng với bot = Telegram user id, nên người đăng nhập web và người dùng bot là cùng một dòng.
- `products`
  - `id BIGSERIAL PK`, `shop TEXT NOT NULL` (tiki | cellphones | fptshop | tgdd), `external_id TEXT NOT NULL`, `canonical_url TEXT NOT NULL`, `title TEXT`, `image_url TEXT`
  - `current_price BIGINT`, `list_price BIGINT` (giá gốc/giá gạch ngang), `in_stock BOOLEAN`
  - `status TEXT` (pending | active | unavailable | broken), `fail_count INT DEFAULT 0`
  - `last_checked_at`, `next_check_at TIMESTAMPTZ`, `last_viewed_at`, `created_at`
  - `variant_id TEXT NOT NULL DEFAULT ''` (biến thể màu/dung lượng hoặc seller/SKU con như `spid` của Tiki), `variant_label TEXT`
  - `UNIQUE (shop, external_id, variant_id)`; index `(next_check_at)` cho scheduler.
  - **Định nghĩa "một sản phẩm" (quyết định của người thiết kế):** đúng biến thể/seller mà link trỏ tới. Khi chuẩn hóa URL chỉ bỏ tham số tracking, **giữ** tham số xác định biến thể/seller. Link không chỉ định biến thể → lấy biến thể mặc định trang hiển thị.
  - **Định nghĩa "giá" (quyết định của người thiết kế):** giá bán công khai cho khách vãng lai mua online, không tính coupon, giá thành viên, giá trả góp hay ưu đãi thanh toán. Sàn có giá theo tỉnh (TGDĐ) → cố định một khu vực mặc định (TP.HCM) cấu hình qua env.
- `product_prices`
  - `id BIGSERIAL PK`, `product_id FK`, `price BIGINT NOT NULL`, `list_price BIGINT`, `in_stock BOOLEAN`, `recorded_at TIMESTAMPTZ DEFAULT NOW()`
  - index `(product_id, recorded_at DESC)`
  - Chỉ ghi khi giá/tồn kho thay đổi **hoặc** đã quá 24h kể từ bản ghi trước (giữ bảng gọn mà biểu đồ vẫn liền mạch).
- `watches`
  - `id SERIAL PK`, `chat_id FK users ON DELETE CASCADE`, `product_id FK`, `target_price BIGINT NULL`, `notify_any_drop BOOLEAN DEFAULT FALSE`, `is_active BOOLEAN DEFAULT TRUE`, `armed BOOLEAN DEFAULT TRUE`, `last_notified_at`, `created_at`
  - `UNIQUE (chat_id, product_id)`
  - Giới hạn MVP: tối đa 30 watch đang bật / người dùng (tránh lạm dụng).

**Migration:** chuyển sang **Alembic**. Revision đầu tiên là "baseline" khớp đúng `SCHEMA_SQL` hiện tại (dùng `IF NOT EXISTS` để chạy an toàn trên DB đang có dữ liệu). Sau khi baseline chạy trên cụm, bỏ việc chạy `SCHEMA_SQL` trong `create_db_pool`. Migration chạy bằng Job có annotation `argocd.argoproj.io/hook: PreSync`. Mọi migration phải tương thích ngược với bản code cũ đang chạy (chỉ thêm cột/bảng; đổi/xóa thì tách 2 lần deploy).

### 6.2 Adapter cho từng sàn

Giữ tinh thần plugin như `app/crawlers`. Interface mới (ví dụ `app/shops/base.py`):

- `match(url) -> bool`
- `parse_url(url) -> (shop, external_id, canonical_url)` — chuẩn hóa link (bỏ tham số tracking, link rút gọn, link mobile) để hai link khác nhau của cùng sản phẩm thành một `products`.
- `async fetch(product) -> ProductSnapshot(title, price, list_price, in_stock, image_url)` hoặc ném lỗi phân loại được (`NotFound`, `Blocked`, `ParseError`, `Transient`).

Thứ tự ưu tiên khi viết adapter: API JSON công khai (Tiki) → dữ liệu nhúng trong HTML (JSON-LD/`__NEXT_DATA__`/script state) → parse HTML → Playwright (chỉ khi thật cần, xem 6.8).

Mỗi adapter có test với HTML/JSON mẫu đã lưu (fixtures) để CI phát hiện parser hỏng mà không cần gọi mạng.

**Lịch cào:** sản phẩm có ít nhất 1 watch đang bật: mỗi 2 giờ; không có watch nhưng có người xem trong 7 ngày: mỗi 24 giờ; còn lại: dừng cào. Thêm jitter ngẫu nhiên để không dồn cục.

**Lịch sự với sàn:** giới hạn tốc độ theo domain dùng token bucket trên `redis-queue` (mặc định 1 request / 2 giây / sàn, cấu hình được qua values). User-Agent định danh rõ. Gặp `Blocked` → lùi thời gian (exponential backoff) cho cả domain.

### 6.3 Hàng đợi & worker

- **Redis riêng cho hàng đợi** (`redis-queue`, StatefulSet + PVC nhỏ, `appendonly yes`, `maxmemory-policy noeviction`). Redis cache hiện tại giữ nguyên LRU. Lý do: với chính sách LRU + không persistence, job trong stream có thể bị xóa âm thầm.
- Stream `crawl:products`, consumer group `product-workers`. Message: `{product_id, reason: scheduled|new|manual}`.
- `scheduler`: trong một transaction, chọn sản phẩm `next_check_at <= now()` (giới hạn lô, `FOR UPDATE SKIP LOCKED`), dời `next_check_at` lên trước, rồi `XADD`. Nhờ dời trước nên chạy chồng hoặc chạy lại không tạo job trùng.
- Thêm sản phẩm mới từ web: API `XADD` ngay với `reason=new` để người dùng thấy giá trong vài giây.
- `product_worker`: `XREADGROUP` → xử lý → `XACK`. Message bị kẹt (worker chết giữa chừng) được nhận lại bằng `XAUTOCLAIM` sau N phút. Lỗi liên tiếp ≥ 5 lần → `status=broken`. **Xử lý `broken` (quyết định của người thiết kế):**
  - Sản phẩm `broken` vẫn được thử lại tự động mỗi 24h; thành công → về `active`, reset `fail_count`.
  - Lỗi `NotFound` lặp lại → `status=unavailable` (sản phẩm đã bị gỡ), cũng thử lại mỗi 24h.
  - Người theo dõi nhận **một** tin báo khi sản phẩm chuyển sang `broken`/`unavailable`; giao diện hiển thị trạng thái này trên trang sản phẩm và danh sách theo dõi.
  - Lệnh bot chỉ cho `ADMIN_CHAT_ID`: `/admin_reset <shop>` để đặt lại toàn bộ sản phẩm `broken` của một sàn sau khi sửa parser (cào lại ngay).
- Stream có `MAXLEN ~` để không phình vô hạn.

### 6.4 Logic cảnh báo

Khi worker ghi được giá mới cho sản phẩm, xét mọi watch đang bật của sản phẩm đó:

- Có `target_price`: nếu `armed` và `price <= target_price` → gửi báo, đặt `armed=false`. Khi giá lên lại trên `target_price` → `armed=true` (để lần giảm sau lại báo). Không dùng cooldown theo giờ như cảnh báo vàng.
- `notify_any_drop`: báo khi giá giảm so với lần ghi trước (ngưỡng tối thiểu 1% để tránh nhiễu).
- Sản phẩm hết hàng → không báo giá; có hàng lại → (MVP: không báo riêng; để sau).

Worker không gọi Telegram trực tiếp mà `XADD notify:telegram {chat_id, text, kind, ref_id}`. `notifier` đọc stream và gửi với giới hạn tốc độ của Telegram (~25 tin/giây toàn cục, 1 tin/giây/chat). Lỗi 403 (người dùng chặn bot) → `users.can_receive_messages=false`, tắt gửi. Lỗi 429 → chờ theo `retry_after`.

Cảnh báo vàng/BTC hiện tại (`app.worker`) giữ nguyên cách gửi trực tiếp trong MVP; có thể chuyển sang notifier sau.

### 6.5 API (FastAPI)

Tiền tố `/api`. Schema OpenAPI được dùng để sinh kiểu TypeScript cho frontend (giữ hợp đồng API ↔ web).

| Method | Đường dẫn | Mô tả | Cần đăng nhập |
|---|---|---|---|
| POST | `/api/auth/telegram` | Nhận dữ liệu Telegram Login, kiểm tra chữ ký HMAC theo đặc tả Telegram + `auth_date` không quá 1 ngày, upsert `users`, tạo session | — |
| POST | `/api/auth/logout` | Hủy session | ✔ |
| GET | `/api/me` | Thông tin người dùng | ✔ |
| POST | `/api/products` | `{url}` → nhận diện sàn, chuẩn hóa, upsert, đẩy job nếu mới; trả product (có thể `status=pending`) | — (giới hạn tốc độ theo IP) |
| GET | `/api/products/{id}` | Chi tiết + thống kê min/max 30/90 ngày + nhãn giá | — |
| GET | `/api/products/{id}/history?range=7d\|30d\|90d\|all` | Chuỗi giá cho biểu đồ | — |
| GET | `/api/products/drops` | Sản phẩm giảm giá mạnh nhất 24h (trang chủ) | — |
| GET/POST | `/api/watches` | Danh sách / tạo watch | ✔ |
| PATCH/DELETE | `/api/watches/{id}` | Sửa ngưỡng, bật/tắt, xóa | ✔ |
| GET | `/api/market` | Giá vàng/BTC mới nhất (đọc Redis cache có sẵn, fallback DB) | — |
| GET | `/api/market/{symbol}/history?range=` | Lịch sử từ `price_history` | — |
| GET | `/healthz`, `/readyz` | Liveness / readiness (readiness chỉ chặn khi DB lỗi; Redis cache lỗi chỉ được báo cáo, API tự chuyển sang Postgres) | — |
| GET | `/metrics` | Prometheus | — (chỉ trong cụm) |

Session: cookie `httpOnly`, `Secure` (khi có HTTPS), `SameSite=Lax`, giá trị là session id ngẫu nhiên. **Lưu session trong bảng Postgres `sessions`** (`id TEXT PK` — lưu hash của session id, `chat_id FK`, `created_at`, `expires_at`, TTL 30 ngày) — quyết định của người thiết kế: Redis cache là LRU, không persistence, restart sẽ đăng xuất mọi người. Không dùng JWT để có thể thu hồi session.

Giới hạn tốc độ: `POST /api/products` và `/api/auth/telegram` giới hạn theo IP, bộ đếm đặt trên `redis-queue` (có persistence, không bị LRU xóa).

### 6.6 Đăng nhập Telegram & môi trường dev

- Dùng **Telegram Login Widget** với `data-request-access="write"` để bot được phép nhắn cho người dùng chưa từng `/start`.
- **Môi trường (chủ dự án xác nhận):** cụm VM hiện tại là **môi trường thử (dev)**, không mở cho người dùng thật. Người dùng thật chỉ truy cập sau khi chuyển lên VPS (giai đoạn 5, ngoài phạm vi thiết kế này). Vì vậy MVP chỉ cần **một môi trường** (`ENV=dev`); chart cần sẵn chỗ cho file values thứ hai (`values-prod.yaml`) để dùng khi lên VPS, nhưng chưa phải dựng ArgoCD app thứ hai.
- Khi lên VPS: nên tạo **bot Telegram riêng cho test** (quyết định của người thiết kế), vì mỗi bot chỉ gắn được một domain đăng nhập. Bot hiện tại dùng cho production.
- Widget chỉ chạy trên domain đã `/setdomain` với BotFather. Vì cụm VM dùng `*.local`:
  - Bật cờ `AUTH_DEV_LOGIN=true` (chỉ trong môi trường dev, mặc định `false`) cho phép đăng nhập giả bằng một `chat_id` nhập tay. API **từ chối khởi động** nếu cờ này bật mà `ENV=production`.
  - Đăng nhập thật được kiểm thử khi có domain (giai đoạn 5 VPS) hoặc qua tunnel có domain.

### 6.7 Frontend (React)

- Vite + React + TypeScript, React Router, TanStack Query (gọi API, cache, polling), Tailwind CSS. Thư viện biểu đồ: người xây chọn (Recharts hoặc lightweight-charts).
- Trang:
  1. **Trang chủ:** ô dán link lớn; "Giảm giá mạnh 24h"; widget giá vàng/BTC.
  2. **Sản phẩm `/p/:id`:** ảnh, tên, sàn, giá hiện tại vs giá niêm yết, nhãn giá, biểu đồ với lựa chọn khoảng thời gian, min/max 30/90 ngày, nút "Theo dõi giá" (mở form đặt ngưỡng; chưa đăng nhập thì mời đăng nhập). Khi `status=pending` hiển thị "đang lấy giá…" và polling vài giây/lần tới khi có giá.
  3. **Theo dõi của tôi `/me/watches`:** bảng watch, sửa ngưỡng, bật/tắt, xóa; giá hiện tại và khoảng cách tới ngưỡng.
  4. **Thị trường `/market`:** vàng SJC/DOJI/thế giới, BTC, biểu đồ, chênh lệch SJC − thế giới.
- Tiếng Việt, định dạng tiền VND theo kiểu hiện có (`95.000.000 đ`). Responsive cho điện thoại (phần lớn người dùng mở link từ Telegram trên điện thoại).
- **Nhãn giá** (cần ≥ 14 ngày dữ liệu, nếu không hiển thị "Chưa đủ dữ liệu"):
  - "Giá tốt": giá hiện tại ≤ giá thấp nhất 90 ngày × 1.02.
  - "Nghi sale ảo": trong 30 ngày qua giá từng bị nâng lên ≥ 10% rồi mới giảm, và giá hiện tại không thấp hơn mức trước khi nâng. Ngưỡng cụ thể người xây có thể tinh chỉnh; logic nằm phía API.
  - Còn lại: "Bình thường".

### 6.8 Playwright

Không đưa vào MVP trừ khi một trong bốn sàn bắt buộc phải render JS mới lấy được giá. Nếu cần: tạo image riêng `price-bot-browser` (Playwright rất nặng, không nhét vào image chính), stream riêng `crawl:products:browser`, Deployment riêng với giới hạn tài nguyên chặt, KEDA scale 0..2. Adapter khai báo `needs_browser = True` để scheduler đẩy vào đúng stream.

### 6.9 Hạ tầng & GitOps (repo `price-bot-gitops`)

Thêm vào chart `price-bot`:
- `api-deployment.yaml` (+ Service, readiness/liveness, resources), `web-deployment.yaml` (+ Service), `ingress.yaml` (host cấu hình qua values; `/api` → api, `/` → web; sẵn chỗ cho TLS/cert-manager), `scheduler-cronjob.yaml`, `product-worker-deployment.yaml` + `ScaledObject` (KEDA, trigger `redis-streams` theo lag của consumer group, min 0 / max 3), `notifier-deployment.yaml`, `redis-queue.yaml` (StatefulSet + PVC), `migrate-job.yaml` (PreSync hook).
- `values.yaml`: tách `image` (Python) và `web.image`; mỗi thành phần có khối `resources` riêng; thêm `ingress.host`, `auth.devLogin`, giới hạn tốc độ theo sàn.
- Secret mới (tạo tay như hiện nay, không vào Git): `SESSION_SECRET` (nếu cần ký), thêm vào `price-bot-secret`.
- **KEDA** cài một lần ở cấp cụm (Helm, namespace `keda`), giống cách cài kube-prometheus-stack; ghi vào README gitops.
- Web image: multi-stage (node build → `nginx:alpine`), SPA fallback về `index.html`, cache dài hạn cho asset có hash, `no-cache` cho `index.html`.
- HPA cho `api` theo CPU: chỉ bật sau khi xác nhận/cài metrics-server; nằm ở giai đoạn sau, không chặn MVP.
- **Ngân sách tài nguyên:** cụm là 1 node VM 8GB RAM / 4 CPU, đã chạy Postgres, Redis, MinIO, Pushgateway, kube-prometheus-stack, ArgoCD. Giữ các thành phần tách riêng như thiết kế, nhưng:
  - Tổng `requests` của các thành phần mới ≤ ~1GB RAM / 1 CPU; `limits` mỗi pod Python ≤ 256Mi (worker có Playwright ngoại lệ, ≤ 768Mi, tối đa 1 pod).
  - KEDA cho `product_worker`: min 0, **max 3** (thay vì 5).
  - `api` 1 replica, `web` 1 replica (nginx ~32Mi), `notifier` 1 replica, `redis-queue` maxmemory 64mb.
  - Kiểm tra `kubectl top`/Grafana sau mỗi giai đoạn; nếu node thiếu RAM thì gộp `notifier` vào `product_worker` trước tiên.
- Postgres PVC: theo dõi dung lượng; tăng lên 5Gi khi bảng `product_prices` lớn dần (ước lượng MVP còn rất nhỏ).

### 6.10 CI (repo `price-bot-app`)

- Thêm job **test** chạy trước build: `pytest` (adapter fixtures, logic cảnh báo, kiểm tra chữ ký Telegram, nhãn giá), `ruff`; frontend `npm ci && npm run lint && npm run build`.
- Build theo đường dẫn thay đổi: `app/**`, `requirements.txt`, `Dockerfile` → image Python; `web/**` → image web. Có thể build cả hai khi không chắc.
- **Thay `sed` bằng `yq`** để cập nhật đúng khóa (`.image.tag` và `.web.image.tag`) trong `values.yaml` của gitops.
- Quét lỗ hổng image bằng Trivy (báo cáo, chưa chặn build ở MVP).

### 6.11 Observability

Metric mới (Prometheus, qua `/metrics` của api/worker/notifier — các Deployment chạy lâu nên scrape trực tiếp, không cần Pushgateway; scheduler CronJob đẩy qua Pushgateway như crawler cũ):
- `product_crawl_total{shop, result}` (ok | not_found | blocked | parse_error | transient)
- `product_crawl_duration_seconds{shop}` (Histogram)
- `crawl_queue_lag` (hoặc dùng redis-exporter)
- `notifications_sent_total{result}`
- HTTP metric của API (độ trễ, mã lỗi) qua thư viện instrumentator.

Cảnh báo mới (PrometheusRule → Alertmanager → Telegram admin như hiện tại):
- Tỷ lệ `ok` của một sàn < 50% trong 30 phút → adapter có thể đã hỏng do sàn đổi giao diện.
- Lag hàng đợi tăng liên tục 30 phút.
- Notifier lỗi liên tục.
- API tỷ lệ 5xx > 5% trong 10 phút.

Thêm dashboard Grafana "Product tracker" (crawl theo sàn, lag, thông báo, API).

### 6.12 Thứ tự triển khai (không làm hỏng hệ thống đang chạy)

Mỗi giai đoạn deploy được độc lập và để hệ thống ở trạng thái dùng được:

1. **Nền móng:** Alembic baseline + PreSync Job; `redis-queue`; CI có test + `yq` + build 2 image; khung `app.api` + `web/`; Ingress; trang **Thị trường** (dùng dữ liệu vàng/BTC có sẵn). → Website đầu tiên lên sóng, có giá trị ngay.
2. **Sản phẩm:** bảng `products`/`product_prices`; adapter Tiki trước, rồi 3 sàn còn lại; `scheduler` + `product_worker` + KEDA; trang sản phẩm + biểu đồ; metric & alert crawl.
3. **Tài khoản & cảnh báo:** Telegram Login (+ dev login); `watches`; `notifier`; trang "Theo dõi của tôi"; logic armed/re-arm.
4. **Hoàn thiện:** nhãn giá (đủ dữ liệu sau ~2 tuần), "Giảm mạnh 24h", dashboard Grafana, HPA cho API, (tùy chọn) lệnh bot `/watch <link>`, Playwright nếu cần.

Sau mỗi giai đoạn chạy lại diễn tập khôi phục backup (đã có quy trình) và kiểm tra thêm bảng mới.

## 7. Để lại cho người xây quyết định

- Thư viện biểu đồ, cấu trúc component, thư viện UI cụ thể.
- Cách parse cụ thể của từng sàn (sau khi khảo sát trang thật), và sàn nào cần Playwright.
- Thư viện client Redis Streams (tự viết trên `redis.asyncio` hay dùng thư viện).
- Cấu trúc thư mục trong `app/` (gợi ý: `app/api/`, `app/shops/`, `app/queue/`, `app/notifier/`).
- Tinh chỉnh ngưỡng nhãn giá, chu kỳ cào, giới hạn tốc độ (đặt qua values/env).
- Có gộp `scheduler` vào CronJob `app.worker` cũ hay tách riêng (thiết kế ưu tiên tách riêng).
