# price-bot-app

Mã nguồn ứng dụng **Price & News Hunter Bot** chạy trên Kubernetes theo luồng GitOps (GitHub Actions -> GHCR -> ArgoCD).

## Cấu trúc thư mục
- `app/main.py`: Chạy Telegram Bot (`aiogram` Long Polling).
- `app/worker.py`: Tiến trình chạy bởi K8s `CronJob` định kỳ để cào giá, lưu lịch sử vào PostgreSQL, cache vào Redis và bắn cảnh báo Telegram.
- `app/crawlers/`: Kiến trúc dạng Plugin dễ mở rộng (`gold_vn.py`, `global_market.py`, `tech_jobs.py`).
- `app/api/`: FastAPI cho website (`python -m app.api`, cổng 8080): `/api/market`, `/api/market/{symbol}/history`, `/healthz`, `/readyz`, `/metrics`.
- `migrations/` + `alembic.ini`: schema database do Alembic quản lý (`alembic upgrade head`, chạy bằng Job trên K8s).
- `web/`: giao diện React (Vite + TypeScript), image riêng `price-bot-web` (nginx).
- `openapi.json`: schema API, sinh bằng `python scripts/export_openapi.py`; frontend sinh kiểu TS bằng `npm run gen:api`.
- `.github/workflows/ci.yaml`: chạy test (pytest, ruff, vitest, oxlint), build image `price-bot-app` / `price-bot-web` theo thư mục thay đổi, quét Trivy, rồi cập nhật tag sang repo `price-bot-gitops` bằng `yq`.

## Chạy test cục bộ
```bash
docker compose -f docker-compose.test.yml up -d
pip install -r requirements-dev.txt
export TEST_DATABASE_URL=postgresql://postgres:test@localhost:55432/postgres
export TEST_REDIS_URL=redis://localhost:56379/15
pytest && ruff check app tests scripts migrations
cd web && npm ci && npm test && npm run lint && npm run build
```

## Thiết lập GitHub Actions Secret
Vào **Settings -> Secrets and variables -> Actions** của repo này trên GitHub, thêm secret:
- `GITOPS_TOKEN`: Personal Access Token (classic) có quyền `repo` để workflow tự commit mã image mới sang repo `price-bot-gitops`.

## Dựng máy đọc Shopee (extension `extension/`)
Shopee chặn mọi truy cập tự động. Máy đọc là một Chrome **thật** (không tự động hóa) đã đăng nhập tài khoản Shopee
phụ; extension mở trang sản phẩm theo lịch server giao, **chỉ đọc** dữ liệu trang tự tải ("Giá Sau Voucher") và gửi về
`/api/agent/*`. Không giải captcha, không giả trình duyệt: gặp captcha/mất đăng nhập là dừng và báo admin.

1. **Chuẩn bị máy** (Windows luôn bật, cùng mạng LAN với VM):
   - Settings → System → Power: *Sleep = Never*. Chrome mở sẵn khi khởi động (`shell:startup` → shortcut Chrome).
   - Thêm `<IP-node> pricebot.local` vào `C:\Windows\System32\drivers\etc\hosts`, mở được `http://pricebot.local:<NodePort>/`.
   - Đăng nhập **tài khoản Shopee phụ** trên Chrome đó (không dùng tài khoản mua hàng chính: có thể bị khóa).
2. **Build extension** (Windows, Git Bash): `cd extension && npm ci && npm run build` → thư mục `extension/dist/`.
   (Hoặc tải artifact `shopee-agent-extension` từ GitHub Actions và giải nén.)
3. **Cài**: `chrome://extensions` → bật *Developer mode* → *Load unpacked* → chọn `extension/dist`.
4. **Cấu hình**: chuột phải icon extension → *Options* → nhập `http://pricebot.local:<NodePort>` và token
   (`AGENT_TOKEN`, README gitops) → *Lưu* → chấp nhận quyền truy cập máy chủ đó.
5. **Kiểm tra**: bấm icon → *Trạng thái: Đang chạy*. Extension mở một cửa sổ riêng để đọc trang — để yên cửa sổ đó.
   Trên Grafana (dashboard "Product tracker", hàng *Shopee agent*): *Heartbeat cuối* < 2 phút.
6. **Khi bot báo captcha / mất đăng nhập**: mở Chrome trên máy đọc, giải captcha hoặc đăng nhập lại Shopee, rồi bấm
   icon extension → **Tiếp tục**.
7. **Extension tự tạm dừng** khi 3 trang liên tiếp không đọc được dữ liệu (thường do Shopee đổi trang hoặc
   extension lỗi): popup ghi lý do, trang sản phẩm Shopee hiện "Máy đọc Shopee đang tạm gián đoạn". Mở thử một trang
   sản phẩm Shopee trong Chrome đó; nếu trang hiển thị bình thường, bấm **Tiếp tục**; nếu vẫn tự dừng, báo lỗi để sửa
   extension.
