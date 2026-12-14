import type { PriceLabel } from '../lib/api'
import { PRICE_LABEL_TEXT } from '../lib/priceLabel'

const STYLE: Record<PriceLabel, string> = {
  good: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  fake_sale: 'bg-red-50 text-red-700 ring-red-200',
  normal: 'bg-slate-50 text-slate-600 ring-slate-200',
  insufficient_data: 'bg-slate-50 text-slate-500 ring-slate-200',
}

const HINT: Partial<Record<PriceLabel, string>> = {
  good: 'Giá hiện tại gần mức thấp nhất 90 ngày',
  fake_sale: 'Giá từng bị nâng lên ít nhất 10% trong 30 ngày qua rồi mới giảm',
  insufficient_data: 'Cần ít nhất 14 ngày lịch sử giá',
}

/** Nhãn đánh giá giá (tính phía API). */
export default function PriceLabelBadge({ label }: { label: PriceLabel }) {
  return (
    <span title={HINT[label]} className={`rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${STYLE[label]}`}>
      {PRICE_LABEL_TEXT[label]}
    </span>
  )
}
