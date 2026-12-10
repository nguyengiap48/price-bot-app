import uvicorn

from app.config import settings

if __name__ == "__main__":
    uvicorn.run(
        "app.api.main:app",
        host="0.0.0.0",
        port=settings.API_PORT,
        # Pod chỉ nhận traffic từ ingress trong cụm: tin X-Forwarded-For để lấy IP thật (giới hạn tốc độ theo IP)
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
