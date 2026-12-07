import logging
import httpx
from app.crawlers.base import BasePriceCrawler, PriceRecord

logger = logging.getLogger("pricebot.crawler.global_market")

TROY_OUNCE_TO_LUONG = 1.20565  # 1 lượng vàng = 1.20565 troy ounce
FALLBACK_USD_VND = 25500


class GlobalMarketCrawler(BasePriceCrawler):
    """Plugin lấy giá Vàng thế giới quy đổi VND/lượng & Bitcoin qua JSON API công khai."""

    name = "global_market"
    COINGECKO_URL = (
        "https://api.coingecko.com/api/v3/simple/price"
        "?ids=pax-gold,bitcoin&vs_currencies=vnd"
    )

    async def fetch_prices(self) -> list[PriceRecord]:
        results: list[PriceRecord] = []
        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                resp = await client.get(self.COINGECKO_URL)
                resp.raise_for_status()
                data = resp.json()

                if "pax-gold" in data and "vnd" in data["pax-gold"]:
                    vnd_per_luong = int(float(data["pax-gold"]["vnd"]) * TROY_OUNCE_TO_LUONG)
                    results.append(
                        PriceRecord(
                            symbol="xau_vnd",
                            name="Vàng Thế Giới quy đổi",
                            buy_price=vnd_per_luong,
                            sell_price=vnd_per_luong,
                            unit="VND/lượng",
                            source_url="https://www.coingecko.com/en/coins/pax-gold",
                        )
                    )

                if "bitcoin" in data and "vnd" in data["bitcoin"]:
                    btc_vnd = int(data["bitcoin"]["vnd"])
                    results.append(
                        PriceRecord(
                            symbol="btc_vnd",
                            name="Bitcoin (BTC)",
                            buy_price=btc_vnd,
                            sell_price=btc_vnd,
                            unit="VND/BTC",
                            source_url="https://www.coingecko.com/en/coins/bitcoin",
                        )
                    )
                if results:
                    logger.info("global_market lấy thành công %d mã từ CoinGecko.", len(results))
                    return results
            except Exception as exc:
                logger.warning("CoinGecko lỗi hoặc giới hạn tốc độ, chuyển sang Binance fallback: %s", exc)

            # Fallback sang Binance Public Ticker nếu CoinGecko bị rate-limit
            try:
                paxg_resp = await client.get("https://api.binance.com/api/v3/ticker/price?symbol=PAXGUSDT")
                btc_resp = await client.get("https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT")
                paxg_resp.raise_for_status()
                btc_resp.raise_for_status()

                paxg_vnd_luong = int(float(paxg_resp.json()["price"]) * FALLBACK_USD_VND * TROY_OUNCE_TO_LUONG)
                btc_vnd = int(float(btc_resp.json()["price"]) * FALLBACK_USD_VND)

                results.extend([
                    PriceRecord(
                        symbol="xau_vnd",
                        name="Vàng Thế Giới quy đổi",
                        buy_price=paxg_vnd_luong,
                        sell_price=paxg_vnd_luong,
                        unit="VND/lượng",
                        source_url="https://www.binance.com/en/trade/PAXG_USDT",
                    ),
                    PriceRecord(
                        symbol="btc_vnd",
                        name="Bitcoin (BTC)",
                        buy_price=btc_vnd,
                        sell_price=btc_vnd,
                        unit="VND/BTC",
                        source_url="https://www.binance.com/en/trade/BTC_USDT",
                    ),
                ])
                logger.info("global_market lấy thành công 2 mã từ Binance fallback.")
            except Exception as exc:
                logger.error("Lỗi khi lấy giá thị trường quốc tế (cả chính và phụ): %s", exc)

        return results
