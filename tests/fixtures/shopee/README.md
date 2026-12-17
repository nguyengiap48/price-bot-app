# Fixture Shopee `get_pc`

Thu ngày 2026-12-17 trên Chrome thật đã đăng nhập (tài khoản phụ), bằng cách đọc lại response
`/api/v4/pdp/get_pc` mà chính trang sản phẩm đã tải. Đã rút gọn: chỉ giữ các trường dưới đây,
**đã bỏ `data.account` và mọi thông tin người dùng**. `get_pc_range.json` chỉ giữ 4/72 phân loại.

- Link mở được: `https://shopee.vn/product/<shopid>/<itemid>` → trang sản phẩm, URL giữ nguyên, có gọi
  `get_pc?item_id=<itemid>&shop_id=<shopid>…`.
- Tiền ×100.000 (`13900000000` = 139.000 đ).
- `get_pc_voucher.json`: `product_price.price.single_value` = giá sau voucher (139.000), `item.price` = giá shop
  (144.000), `final_price_info.final_price_vouchers.shop_voucher` = mã đã áp (giảm 5.000).
- `get_pc_range.json`: `product_price.price.single_value = -1`, giá nằm ở `range_min`/`range_max`;
  `final_price_info = null` (không có voucher được áp).

## Tồn kho
Shopee ẩn số lượng (`stock`, `normal_stock` = null). Dùng:
- `item.is_unavailable` (true → hết hàng/ngừng bán),
- `item.models[].has_stock` (có ít nhất một phân loại còn hàng → còn hàng),
- `item.stock_display` ("CÒN HÀNG" khi còn; giá trị khác coi là hết) khi không có models.

Chưa thu được mẫu hết hàng thật; quy tắc trên suy từ tên trường.
