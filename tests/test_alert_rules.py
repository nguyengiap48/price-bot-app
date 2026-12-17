from app.alerts.messages import price_alert_text, status_notice_text
from app.alerts.rules import WatchDecision, evaluate_watch


def ev(**kw):
    base = dict(target_price=None, notify_any_drop=False, armed=True, prev_price=None, price=100, in_stock=True)
    return evaluate_watch(**{**base, **kw})


def test_target_fires_once_then_rearms():
    assert ev(target_price=100, armed=True, price=100) == WatchDecision("target", False)
    assert ev(target_price=100, armed=False, price=90) == WatchDecision(None, False)    # đứng dưới ngưỡng: im
    assert ev(target_price=100, armed=False, price=101) == WatchDecision(None, True)    # lên lại: bật lại
    assert ev(target_price=100, armed=True, price=95) == WatchDecision("target", False)


def test_out_of_stock_never_notifies_or_changes_armed():
    assert ev(target_price=100, armed=True, price=50, in_stock=False) == WatchDecision(None, True)
    assert ev(target_price=100, armed=False, price=500, in_stock=False) == WatchDecision(None, False)


def test_drop_needs_one_percent():
    assert ev(notify_any_drop=True, prev_price=10_000, price=9_900).notify == "drop"
    assert ev(notify_any_drop=True, prev_price=10_000, price=9_901).notify is None
    assert ev(notify_any_drop=True, prev_price=None, price=1).notify is None


def test_target_wins_over_drop():
    assert ev(target_price=100, notify_any_drop=True, prev_price=200, price=100).notify == "target"


def test_drop_still_fires_while_target_disarmed():
    assert ev(target_price=100, notify_any_drop=True, armed=False, prev_price=90, price=80) == WatchDecision("drop", False)


def test_texts_escape_and_link():
    t = price_alert_text("target", product_id=5, title="<iPhone>", shop="tgdd", url="https://x/a?b=1&c=2",
                         price=31990000, prev_price=None, target_price=32000000, base_url="http://pricebot.local:30080")
    assert "&lt;iPhone&gt;" in t and "31.990.000 đ" in t and "32.000.000 đ" in t
    assert "Thế Giới Di Động: https://x/a?b=1&amp;c=2" in t and t.endswith("Lịch sử giá: http://pricebot.local:30080/p/5")
    s = status_notice_text("unavailable", product_id=5, title=None, shop="tiki", base_url="")
    assert "Sản phẩm #5" in s and "Lịch sử giá" not in s
    d = price_alert_text("drop", product_id=5, title="A", shop="tiki", url="u", price=9_000, prev_price=10_000,
                         target_price=None, base_url="")
    assert "Giá giảm 10%" in d and "10.000 đ → <b>9.000 đ</b>" in d
    b = status_notice_text("broken", product_id=5, title="A", shop="fptshop", base_url="")
    assert "Tạm thời không cập nhật được giá" in b and "(FPT Shop)" in b


SHOPEE_VOUCHER = {"shop_voucher": {"code": "NV9S3432", "discount": 5000}, "platform_voucher": None}


def test_shopee_alert_shows_voucher_and_shop_price():
    t = price_alert_text("target", product_id=5, title="Tai nghe", shop="shopee", url="https://shopee.vn/product/1/2",
                         price=139_000, prev_price=150_000, target_price=140_000, base_url="",
                         pre_voucher_price=144_000, voucher_info=SHOPEE_VOUCHER)
    assert "Giá sau voucher (voucher công khai)" in t
    assert "mã shop NV9S3432 (−5.000 đ)" in t
    assert "Giá shop: 144.000 đ" in t
    assert "mã Shopee" not in t


def test_shopee_alert_platform_voucher_and_none():
    both = {**SHOPEE_VOUCHER, "platform_voucher": {"code": None, "discount": 20000}}
    t = price_alert_text("drop", product_id=5, title="A", shop="shopee", url="u", price=119_000, prev_price=139_000,
                         target_price=None, base_url="", pre_voucher_price=144_000, voucher_info=both)
    assert "+ mã Shopee (−20.000 đ)" in t
    none = price_alert_text("drop", product_id=5, title="A", shop="shopee", url="u", price=144_000,
                            prev_price=150_000, target_price=None, base_url="", pre_voucher_price=144_000,
                            voucher_info=None)
    assert "Giá sau voucher (voucher công khai)" in none and "mã" not in none


def test_non_shopee_alert_has_no_voucher_lines():
    t = price_alert_text("drop", product_id=5, title="A", shop="tiki", url="u", price=9_000, prev_price=10_000,
                         target_price=None, base_url="")
    assert "voucher" not in t and "Giá shop" not in t
