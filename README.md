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
