/** Rút dữ liệu cần thiết từ response /api/v4/pdp/get_pc mà chính trang sản phẩm đã tải. */

export const SHOPEE_UNIT = 100000
const BLOCKED_ERROR = 90309999
const IMAGE_BASE = 'https://down-vn.img.susercontent.com/file/'

export type Voucher = { code: string | null; discount: number | null }
export type VoucherInfo = { shop_voucher: Voucher | null; platform_voucher: Voucher | null }

export type AgentProductData = {
  title: string
  price: number
  pre_voucher_price: number | null
  list_price: number | null
  in_stock: boolean
  image_url: string | null
  voucher_info: VoucherInfo | null
}

export type MapResult =
  | { ok: true; data: AgentProductData }
  | { ok: false; reason: 'other_item' | 'parse_error' | 'blocked' }

type Obj = Record<string, unknown>
const isObj = (x: unknown): x is Obj => typeof x === 'object' && x !== null && !Array.isArray(x)
const num = (x: unknown): number | null => (typeof x === 'number' && Number.isFinite(x) ? x : null)
const toVnd = (x: unknown): number | null => {
  const n = num(x)
  return n != null && n > 0 ? Math.round(n / SHOPEE_UNIT) : null
}

function finalPrice(pp: unknown): number | null {
  if (!isObj(pp) || !isObj(pp.price)) return null
  const single = num(pp.price.single_value)
  if (single != null && single > 0) return toVnd(single)
  return toVnd(pp.price.range_min)
}

function voucher(v: unknown, codeKey: string): Voucher | null {
  if (!isObj(v)) return null
  const code = typeof v[codeKey] === 'string' && v[codeKey] ? (v[codeKey] as string) : null
  return { code, discount: toVnd(v.voucher_discount) }
}

function voucherInfo(pp: unknown): VoucherInfo | null {
  if (!isObj(pp) || !isObj(pp.final_price_info) || !isObj(pp.final_price_info.final_price_vouchers)) return null
  const v = pp.final_price_info.final_price_vouchers
  const info = { shop_voucher: voucher(v.shop_voucher, 'voucher_code'), platform_voucher: voucher(v.platform_voucher, 'voucher_code') }
  return info.shop_voucher || info.platform_voucher ? info : null
}

function inStock(item: Obj): boolean {
  if (item.is_unavailable === true) return false
  const models = Array.isArray(item.models) ? item.models.filter(isObj) : []
  if (models.length) return models.some((m) => m.has_stock === true)
  return item.stock_display === 'CÒN HÀNG'
}

export function mapPdp(body: unknown, expectedItemId: string): MapResult {
  if (!isObj(body)) return { ok: false, reason: 'parse_error' }
  if (body.error === BLOCKED_ERROR) return { ok: false, reason: 'blocked' }
  const data = body.data
  if (!isObj(data) || !isObj(data.item)) return { ok: false, reason: 'parse_error' }
  const item = data.item
  if (String(item.item_id) !== expectedItemId) return { ok: false, reason: 'other_item' }
  const shopPrice = toVnd(item.price) ?? toVnd(item.price_min)
  const price = finalPrice(data.product_price) ?? shopPrice
  const title = typeof item.title === 'string' ? item.title.trim().slice(0, 300) : ''
  if (price == null || !title) return { ok: false, reason: 'parse_error' }
  return {
    ok: true,
    data: {
      title,
      price,
      pre_voucher_price: shopPrice,
      list_price: toVnd(item.price_before_discount),
      in_stock: inStock(item),
      image_url: typeof item.image === 'string' && item.image ? IMAGE_BASE + item.image : null,
      voucher_info: voucherInfo(data.product_price),
    },
  }
}
