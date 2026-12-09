import type { Quote } from '../lib/api'
import { formatVnd } from '../lib/format'

type Props = { quote: Quote; selected: boolean; onSelect: () => void }

export default function QuoteCard({ quote, selected, onSelect }: Props) {
  const sameBuySell = quote.buy_price === quote.sell_price
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      className={`rounded-xl border p-4 text-left transition ${
        selected ? 'border-amber-500 bg-amber-50 ring-1 ring-amber-500' : 'border-slate-200 bg-white hover:border-slate-300'
      }`}
    >
      <div className="text-sm text-slate-500">{quote.name}</div>
      <div className="mt-1 text-xl font-semibold text-slate-900">{formatVnd(quote.sell_price)}</div>
      {!sameBuySell && (
        <div className="mt-1 text-xs text-slate-500">
          Mua {formatVnd(quote.buy_price)} | Bán {formatVnd(quote.sell_price)}
        </div>
      )}
      {quote.unit && <div className="mt-1 text-xs text-slate-400">{quote.unit}</div>}
    </button>
  )
}
