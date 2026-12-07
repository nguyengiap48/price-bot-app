# price-bot-app

Mã nguồn ứng dụng **Price & News Hunter Bot** chạy trên Kubernetes theo luồng GitOps (GitHub Actions -> GHCR -> ArgoCD).

## Cấu trúc thư mục
- `app/main.py`: Chạy Telegram Bot (`aiogram` Long Polling).
- `app/worker.py`: Tiến trình chạy bởi K8s `CronJob` định kỳ để cào giá, lưu lịch sử vào PostgreSQL, cache vào Redis và bắn cảnh báo Telegram.
- `app/crawlers/`: Kiến trúc dạng Plugin dễ mở rộng (`gold_vn.py`, `global_market.py`, `tech_jobs.py`).
- `.github/workflows/ci.yaml`: Tự động build Docker image đẩy lên `ghcr.io` và cập nhật tag sang repo `price-bot-gitops`.

## Thiết lập GitHub Actions Secret
Vào **Settings -> Secrets and variables -> Actions** của repo này trên GitHub, thêm secret:
- `GITOPS_TOKEN`: Personal Access Token (classic) có quyền `repo` để workflow tự commit mã image mới sang repo `price-bot-gitops`.
