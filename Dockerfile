FROM python:3.12-slim

WORKDIR /code

# Không tạo file .pyc và đẩy log ra stdout ngay lập tức để xem qua kubectl logs
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini ./
COPY migrations/ ./migrations/
COPY app/ ./app/

# Mặc định chạy Telegram Bot; K8s CronJob sẽ ghi đè thành: python -m app.worker
CMD ["python", "-m", "app.main"]
