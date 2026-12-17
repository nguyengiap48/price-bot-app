import { formatVnd } from '../lib/format'

type Voucher = { code?: string | null; discount?: number | null } | null | undefined
type VoucherInfo = { shop_voucher?: Voucher; platform_voucher?: Voucher } | null | undefined

type Props = {
  shop: string
  preVoucherPrice: number | null | undefined
  voucherInfo: unknown
  // Server tính từ heartbeat của máy đọc (mất kết nối > 30 phút hoặc đang bị chặn)
  agentStale: boolean | null | undefined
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

export default function ShopeePriceNote({ shop, preVoucherPrice, voucherInfo, agentStale }: Props) {
  if (shop !== 'shopee') return null
  const applied = voucherText(voucherInfo as VoucherInfo)
  return (
    <div className="space-y-1 text-sm text-slate-600">
      <div className="font-medium text-slate-700">Giá sau voucher (voucher công khai)</div>
      {preVoucherPrice != null && <div>Giá shop: {formatVnd(preVoucherPrice)}</div>}
      {applied && <div>{applied}</div>}
      {agentStale === true && (
        <div role="status" className="text-amber-700">
          Máy đọc Shopee đang tạm gián đoạn — giá có thể chưa mới
        </div>
      )}
    </div>
  )
}
