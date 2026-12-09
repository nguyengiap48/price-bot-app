import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import PriceChart from '../components/PriceChart'
import QuoteCard from '../components/QuoteCard'
import { fetchHistory, fetchMarket, type RangeKey } from '../lib/api'
import { formatSigned } from '../lib/format'

const RANGE_TABS: { key: RangeKey; label: string }[] = [
  { key: '1d', label: '1N' },
  { key: '7d', label: '7N' },
  { key: '30d', label: '30N' },
  { key: '90d', label: '90N' },
  { key: 'all', label: 'Tất cả' },
]

export default function MarketPage() {
  const market = useQuery({ queryKey: ['market'], queryFn: fetchMarket, refetchInterval: 60_000 })
  const [picked, setPicked] = useState<string | null>(null)
  const [range, setRange] = useState<RangeKey>('7d')

  const quotes = market.data?.quotes ?? []
  const symbol = picked ?? quotes[0]?.symbol ?? null

  const history = useQuery({
    queryKey: ['history', symbol, range],
    queryFn: () => fetchHistory(symbol as string, range),
    enabled: symbol !== null,
  })

  if (market.isPending) {
    return <p className="text-slate-500">Đang tải…</p>
  }
  if (market.isError) {
    return <p className="rounded-lg bg-red-50 p-4 text-red-700">Không tải được dữ liệu</p>
  }
  if (quotes.length === 0) {
    return <p className="rounded-lg bg-slate-100 p-4 text-slate-600">Chưa có dữ liệu giá</p>
  }

  const spread = market.data.spread_sjc_world
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-slate-900">Thị trường vàng & Bitcoin</h1>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {quotes.map((q) => (
          <QuoteCard key={q.symbol} quote={q} selected={q.symbol === symbol} onSelect={() => setPicked(q.symbol)} />
        ))}
      </div>

      {spread !== null && spread !== undefined && (
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-sm text-slate-500">Chênh lệch SJC − Thế giới</div>
          <div className={`mt-1 text-xl font-semibold ${spread >= 0 ? 'text-red-600' : 'text-emerald-600'}`}>
            {formatSigned(spread)}
          </div>
          <div className="mt-1 text-xs text-slate-400">Giá bán SJC so với vàng thế giới quy đổi (VND/lượng)</div>
        </div>
      )}

      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-semibold text-slate-800">{quotes.find((q) => q.symbol === symbol)?.name}</h2>
          <div className="flex gap-1" role="tablist">
            {RANGE_TABS.map((t) => (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={range === t.key}
                onClick={() => setRange(t.key)}
                className={`rounded-md px-3 py-1 text-sm ${
                  range === t.key ? 'bg-slate-900 text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>
        </div>
        {history.isError ? (
          <p className="py-12 text-center text-sm text-red-600">Không tải được lịch sử giá</p>
        ) : history.isPending ? (
          <p className="py-12 text-center text-sm text-slate-500">Đang tải biểu đồ…</p>
        ) : (
          <PriceChart points={history.data.points} />
        )}
      </section>
    </div>
  )
}
