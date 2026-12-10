export const ME = { chat_id: 1, username: 'an', first_name: 'An', photo_url: null }

export const PRODUCT_3 = {
  id: 3,
  shop: 'fptshop',
  url: 'https://fptshop.com.vn/dien-thoai/iphone-17-pro',
  title: 'iPhone 17 Pro',
  image_url: null,
  current_price: 31990000,
  list_price: 34990000,
  in_stock: true,
  status: 'active' as const,
  variant_label: null,
  last_checked_at: '2026-12-10T00:00:00Z',
}

export const WATCH_3 = {
  id: 11,
  product_id: 3,
  target_price: 30000000,
  notify_any_drop: false,
  is_active: true,
  armed: true,
  last_notified_at: null,
  created_at: '2026-12-10T00:00:00Z',
  product: PRODUCT_3,
}
