import uvicorn

from app.config import settings

if __name__ == "__main__":
    uvicorn.run("app.api.main:app", host="0.0.0.0", port=settings.API_PORT, proxy_headers=True)
