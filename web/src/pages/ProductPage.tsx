import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import PriceChart from '../components/PriceChart'
import WatchPanel from '../components/WatchPanel'
import { ApiError, fetchProduct, fetchProductHistory, type ProductRangeKey } from '../lib/api'
import { formatVnd } from '../lib/format'
import { MAX_PENDING_POLLS, nextPollDelay } from '../lib/poll'
import { shopName } from '../lib/shops'
import { STATUS_NOTICE } from '../lib/status'
import PriceLabelBadge from '../components/PriceLabelBadge'
import ShopeePriceNote from '../components/ShopeePriceNote'

const RANGE_TABS: { key: ProductRangeKey; label: string }[] = [
  { key: '7d', label: '7N' },
  { key: '30d', label: '30N' },
  { key: '90d', label: '90N' },
  { key: 'all', label: 'Tất cả' },
]

function Stat({ label, value }: { label: string; value: number | null | undefined }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="text-xs text-slate-500">{label}</div>
      <div className="mt-1 font-semibold text-slate-900">{value == null ? '—' : formatVnd(value)}</div>
    </div>
  )
}

export default function ProductPage() {
  const id = Number(useParams().id)
  const [range, setRange] = useState<ProductRangeKey>('30d')
  const queryClient = useQueryClient()
  const product = useQuery({
    queryKey: ['product', id],
    queryFn: () => fetchProduct(id),
    enabled: Number.isInteger(id) && id > 0,
    refetchInterval: (q) => nextPollDelay(q.state.data?.status, q.state.dataUpdateCount),
  })
  const status = product.data?.status
  const history = useQuery({
    queryKey: ['product-history', id, range, product.data?.last_checked_at],
    queryFn: () => fetchProductHistory(id, range),
    enabled: product.isSuccess && status !== 'pending',
  })

  if (!Number.isInteger(id) || id <= 0 || (product.error instanceof ApiError && product.error.status === 404)) {
    return <p className="rounded-lg bg-slate-100 p-4 text-slate-600">Không tìm thấy sản phẩm</p>
  }
  if (product.isPending) {
    return <p className="text-slate-500">Đang tải…</p>
  }
  if (product.isError) {
    return <p className="rounded-lg bg-red-50 p-4 text-red-700">Không tải được dữ liệu</p>
  }

  const p = product.data
  const shop = shopName(p.shop)
  if (p.status === 'pending') {
    const polls = queryClient.getQueryState(['product', id])?.dataUpdateCount ?? 0
    const gaveUp = polls >= MAX_PENDING_POLLS
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-6 text-slate-700">
        <div className="text-sm text-slate-500">{shop}</div>
        <p className="mt-2">
          {gaveUp ? 'Chưa lấy được giá. Hệ thống sẽ tự thử lại, bạn quay lại sau ít phút.' : 'Đang lấy giá…'}
        </p>
      </div>
    )
  }

  const points = (history.data?.points ?? []).map((pt) => ({ t: pt.t, buy: pt.price, sell: pt.price }))
  return (
    <div className="space-y-6">
      {STATUS_NOTICE[p.status] && (
        <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-800">{STATUS_NOTICE[p.status]}</p>
      )}
      <section className="flex flex-col gap-4 rounded-xl border border-slate-200 bg-white p-4 sm:flex-row">
        {p.image_url && <img src={p.image_url} alt="" className="h-40 w-40 self-center object-contain" />}
        <div className="min-w-0 flex-1 space-y-2">
          <div className="text-sm text-slate-500">{shop}</div>
          <h1 className="text-xl font-bold text-slate-900">{p.title ?? 'Sản phẩm'}</h1>
          {p.variant_label && p.variant_label !== p.title && (
            <div className="text-sm text-slate-500">{p.variant_label}</div>
          )}
          <div className="flex flex-wrap items-baseline gap-3">
            {p.current_price != null && (
              <span className="text-2xl font-bold text-red-600">{formatVnd(p.current_price)}</span>
            )}
            {p.list_price != null && <span className="text-slate-400 line-through">{formatVnd(p.list_price)}</span>}
            <PriceLabelBadge label={p.price_label} />
          </div>
          <ShopeePriceNote
            shop={p.shop}
            preVoucherPrice={p.pre_voucher_price}
            voucherInfo={p.voucher_info}
            lastCheckedAt={p.last_checked_at}
          />
          {p.in_stock != null && (
            <div className={`text-sm ${p.in_stock ? 'text-emerald-700' : 'text-slate-500'}`}>
              {p.in_stock ? 'Còn hàng' : 'Hết hàng'}
            </div>
          )}
          <a href={p.url} target="_blank" rel="noopener noreferrer" className="inline-block text-sm text-sky-700 underline">
            Xem trên {shop}
          </a>
        </div>
      </section>

      <WatchPanel product={p} />

      <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Thấp nhất 30 ngày" value={p.stats.min_30d} />
        <Stat label="Cao nhất 30 ngày" value={p.stats.max_30d} />
        <Stat label="Thấp nhất 90 ngày" value={p.stats.min_90d} />
        <Stat label="Cao nhất 90 ngày" value={p.stats.max_90d} />
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="mb-3 flex gap-1">
          {RANGE_TABS.map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => setRange(tab.key)}
              className={`rounded-md px-3 py-1 text-sm ${range === tab.key ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'}`}
            >
              {tab.label}
            </button>
          ))}
        </div>
        {history.isError ? (
          <p className="py-12 text-center text-sm text-red-600">Không tải được lịch sử giá</p>
        ) : history.isPending ? (
          <p className="py-12 text-center text-sm text-slate-500">Đang tải…</p>
        ) : (
          <PriceChart points={points} />
        )}
      </section>
    </div>
  )
}
