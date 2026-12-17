import { useState } from 'react'
import { formatVnd } from '../lib/format'

type Voucher = { code?: string | null; discount?: number | null } | null | undefined
type VoucherInfo = { shop_voucher?: Voucher; platform_voucher?: Voucher } | null | undefined

// Máy đọc kiểm tra sản phẩm đang theo dõi mỗi ~3 giờ; cũ hơn gấp đôi coi như gián đoạn
const STALE_MS = 6 * 3600 * 1000

type Props = {
  shop: string
  preVoucherPrice: number | null | undefined
  voucherInfo: unknown
  lastCheckedAt: string | null | undefined
}

function voucherText(info: VoucherInfo): string | null {
  const parts: string[] = []
  const shopV = info?.shop_voucher
  if (shopV) {
    parts.push(`mã shop${shopV.code ? ` ${shopV.code}` : ''}${shopV.discount ? ` (−${formatVnd(shopV.discount)})` : ''}`)
  }
  const platformV = info?.platform_voucher
  if (platformV) {
    parts.push(`mã Shopee${platformV.discount ? ` (−${formatVnd(platformV.discount)})` : ''}`)
  }
  return parts.length ? `Đã áp ${parts.join(' + ')}` : null
}

export default function ShopeePriceNote({ shop, preVoucherPrice, voucherInfo, lastCheckedAt }: Props) {
  // Thời điểm mở trang: đủ chính xác cho cảnh báo "giá cũ" (ngưỡng tính bằng giờ)
  const [openedAt] = useState(() => Date.now())
  if (shop !== 'shopee') return null
  const applied = voucherText(voucherInfo as VoucherInfo)
  const stale = lastCheckedAt != null && openedAt - new Date(lastCheckedAt).getTime() > STALE_MS
  return (
    <div className="space-y-1 text-sm text-slate-600">
      <div className="font-medium text-slate-700">Giá sau voucher (voucher công khai)</div>
      {preVoucherPrice != null && <div>Giá shop: {formatVnd(preVoucherPrice)}</div>}
      {applied && <div>{applied}</div>}
      {stale && (
        <div role="status" className="text-amber-700">
          Máy đọc Shopee đang tạm gián đoạn — giá có thể chưa mới
        </div>
      )}
    </div>
  )
}
