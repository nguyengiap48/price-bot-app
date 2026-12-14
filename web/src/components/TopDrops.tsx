import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { fetchTopDrops } from '../lib/api'
import { formatVnd } from '../lib/format'
import { shopName } from '../lib/shops'

/** Mục "Giảm giá mạnh 24h" trên trang chủ; API lỗi thì ẩn để không làm hỏng trang. */
export default function TopDrops() {
  const drops = useQuery({ queryKey: ['top-drops'], queryFn: fetchTopDrops, staleTime: 5 * 60_000 })
  if (drops.isPending || drops.isError) return null
  return (
    <section className="space-y-3">
      <h2 className="text-lg font-semibold text-slate-900">Giảm giá mạnh 24h</h2>
      {drops.data.length === 0 ? (
        <p className="text-sm text-slate-500">Chưa có sản phẩm nào giảm mạnh trong 24 giờ qua.</p>
      ) : (
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {drops.data.map(({ product: p, previous_price, drop_percent }) => (
            <li key={p.id}>
              <Link
                to={`/p/${p.id}`}
                className="flex h-full gap-3 rounded-xl border border-slate-200 bg-white p-3 hover:border-slate-400"
              >
                {p.image_url && <img src={p.image_url} alt="" className="h-16 w-16 shrink-0 object-contain" />}
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="line-clamp-2 text-sm font-medium text-slate-900">{p.title ?? 'Sản phẩm'}</div>
                  <div className="text-xs text-slate-500">{shopName(p.shop)}</div>
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    {p.current_price != null && (
                      <span className="font-bold text-red-600">{formatVnd(p.current_price)}</span>
                    )}
                    <span className="text-xs text-slate-400 line-through">{formatVnd(previous_price)}</span>
                    <span className="rounded bg-red-600 px-1.5 text-xs font-semibold text-white">
                      -{drop_percent}%
                    </span>
                  </div>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
