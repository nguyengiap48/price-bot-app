import logging
import re
import httpx
from bs4 import BeautifulSoup
from app.crawlers.base import BasePriceCrawler, PriceRecord

logger = logging.getLogger("pricebot.crawler.gold_vn")


def _normalize_vn_gold_price(raw_text: str) -> int | None:
    """Chuẩn hóa các định dạng giá vàng (triệu/lượng, nghìn/lượng, nghìn/chỉ) về VND/lượng."""
    cleaned = re.sub(r"[^0-9.,]", "", raw_text).strip()
    if not cleaned:
        return None

    try:
        if re.match(r"^\d{1,3}([.,]\d{3})+$", cleaned):
            val = float(cleaned.replace(".", "").replace(",", ""))
        else:
            val = float(cleaned.replace(",", "."))
    except ValueError:
        return None

    if 50 <= val <= 400:
        return int(val * 1_000_000)      # Đơn vị: triệu đồng / lượng
    if 5_000 <= val <= 40_000:
        return int(val * 10_000)         # Đơn vị: nghìn đồng / chỉ
    if 50_000 <= val <= 400_000:
        return int(val * 1_000)          # Đơn vị: nghìn đồng / lượng
    if 50_000_000 <= val <= 400_000_000:
        return int(val)                  # Đơn vị: VND / lượng
    return None


class VietnamGoldCrawler(BasePriceCrawler):
    """Plugin cào giá vàng SJC & DOJI trong nước từ bảng giá HTML."""

    name = "gold_vn"
    SOURCE_URL = "https://www.24h.com.vn/gia-vang-hom-nay-c425.html"

    async def fetch_prices(self) -> list[PriceRecord]:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            )
        }
        results: list[PriceRecord] = []
        try:
            async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
                resp = await client.get(self.SOURCE_URL)
                resp.raise_for_status()

            soup = BeautifulSoup(resp.text, "lxml")
            targets = {
                "sjc": ("vang_sjc", "Vàng SJC (VN)"),
                "doji": ("vang_doji", "Vàng DOJI (VN)"),
            }
            found_symbols: set[str] = set()

            for row in soup.select("tr"):
                cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th"])]
                if len(cells) < 3:
                    continue
                label = cells[0].lower()
                for keyword, (symbol, display_name) in targets.items():
                    if symbol in found_symbols or keyword not in label:
                        continue
                    nums = [_normalize_vn_gold_price(c) for c in cells[1:]]
                    valid_nums = [n for n in nums if n is not None]
                    if len(valid_nums) >= 2:
                        results.append(
                            PriceRecord(
                                symbol=symbol,
                                name=display_name,
                                buy_price=valid_nums[0],
                                sell_price=valid_nums[1],
                                unit="VND/lượng",
                                source_url=self.SOURCE_URL,
                            )
                        )
                        found_symbols.add(symbol)

            logger.info("gold_vn cào được %d mã giá vàng trong nước.", len(results))
        except Exception as exc:
            logger.error("Lỗi khi cào giá vàng trong nước (%s): %s", self.SOURCE_URL, exc)

        return results
