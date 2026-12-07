import logging
import xml.etree.ElementTree as ET
import httpx
from app.crawlers.base import BaseFeedCrawler, FeedItem

logger = logging.getLogger("pricebot.crawler.tech_jobs")


class TechAndJobsCrawler(BaseFeedCrawler):
    """Plugin săn tin Đồ công nghệ (VnExpress Số Hóa RSS) & Việc làm IT Remote (RemoteOK API)."""

    name = "tech_and_jobs"
    TECH_RSS_URL = "https://vnexpress.net/rss/so-hoa.rss"
    JOBS_API_URL = "https://remoteok.com/api"

    async def fetch_items(self) -> list[FeedItem]:
        items: list[FeedItem] = []
        headers = {"User-Agent": "PriceBotHunter/1.0 (+https://github.com)"}

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
            # 1. Cào RSS Tin công nghệ / Đồ công nghệ
            try:
                resp = await client.get(self.TECH_RSS_URL)
                resp.raise_for_status()
                root = ET.fromstring(resp.text)
                for node in root.findall(".//item")[:20]:
                    title = (node.findtext("title") or "").strip()
                    link = (node.findtext("link") or "").strip()
                    if title and link:
                        items.append(
                            FeedItem(
                                item_id=link,
                                title=title,
                                url=link,
                                category="Đồ Công Nghệ",
                            )
                        )
            except Exception as exc:
                logger.error("Lỗi cào RSS công nghệ: %s", exc)

            # 2. Cào API Việc làm IT
            try:
                resp = await client.get(self.JOBS_API_URL)
                resp.raise_for_status()
                jobs_data = resp.json()
                for job in jobs_data[1:21]:
                    position = job.get("position", "").strip()
                    company = job.get("company", "").strip()
                    url = job.get("url", "").strip()
                    tags = ", ".join(job.get("tags", [])[:4])
                    if position and url:
                        full_title = f"{position} @ {company} [{tags}]"
                        items.append(
                            FeedItem(
                                item_id=str(job.get("id", url)),
                                title=full_title,
                                url=url,
                                category="Việc Làm IT",
                            )
                        )
            except Exception as exc:
                logger.error("Lỗi cào API việc làm IT: %s", exc)

        logger.info("tech_and_jobs thu thập được %d tin mới.", len(items))
        return items
