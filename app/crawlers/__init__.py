from app.crawlers.base import BasePriceCrawler, BaseFeedCrawler, PriceRecord, FeedItem
from app.crawlers.gold_vn import VietnamGoldCrawler
from app.crawlers.global_market import GlobalMarketCrawler
from app.crawlers.tech_jobs import TechAndJobsCrawler

# Đăng ký danh sách Plugin tại đây — muốn mở rộng nguồn mới chỉ cần thêm class vào list
PRICE_CRAWLERS: list[BasePriceCrawler] = [
    VietnamGoldCrawler(),
    GlobalMarketCrawler(),
]

FEED_CRAWLERS: list[BaseFeedCrawler] = [
    TechAndJobsCrawler(),
]

SUPPORTED_SYMBOLS: dict[str, str] = {
    "vang_sjc": "Vàng miếng SJC trong nước (VND/lượng)",
    "vang_doji": "Vàng DOJI trong nước (VND/lượng)",
    "xau_vnd": "Vàng thế giới quy đổi (VND/lượng)",
    "btc_vnd": "Bitcoin theo VND (VND/BTC)",
}


async def collect_all_prices() -> list[PriceRecord]:
    all_records: list[PriceRecord] = []
    for crawler in PRICE_CRAWLERS:
        records = await crawler.fetch_prices()
        all_records.extend(records)
    return all_records


async def collect_all_feeds() -> list[FeedItem]:
    all_items: list[FeedItem] = []
    for crawler in FEED_CRAWLERS:
        items = await crawler.fetch_items()
        all_items.extend(items)
    return all_items
