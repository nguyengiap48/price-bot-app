import { useMutation } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { addProduct } from '../lib/api'
import { SHOP_NAMES } from '../lib/shops'
import TopDrops from '../components/TopDrops'

export default function HomePage() {
  const [url, setUrl] = useState('')
  const navigate = useNavigate()
  const add = useMutation({ mutationFn: addProduct, onSuccess: (p) => navigate(`/p/${p.id}`) })

  function submit(e: FormEvent) {
    e.preventDefault()
    if (url.trim()) add.mutate(url.trim())
  }

  return (
    <div className="space-y-8">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-2xl font-bold text-slate-900">Theo dõi giá sản phẩm</h1>
        <p className="mt-1 text-sm text-slate-500">
          Dán link sản phẩm để xem giá hiện tại, giá thấp nhất và lịch sử giá.
        </p>
        <form onSubmit={submit} className="mt-4 flex flex-col gap-2 sm:flex-row">
          <input
            type="url"
            inputMode="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="Dán link sản phẩm Tiki, CellphoneS, FPT Shop, Thế Giới Di Động, Shopee…"
            className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2.5 text-sm focus:border-slate-900 focus:outline-none"
          />
          <button
            type="submit"
            disabled={!url.trim() || add.isPending}
            className="rounded-lg bg-slate-900 px-5 py-2.5 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-40"
          >
            Xem giá
          </button>
        </form>
        {add.isError && <p className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-700">{add.error.message}</p>}
        <p className="mt-4 text-xs text-slate-400">Hỗ trợ: {Object.values(SHOP_NAMES).join(', ')}</p>
      </section>
      <TopDrops />
      <Link to="/market" className="inline-block text-sm text-slate-600 underline hover:text-slate-900">
        Xem giá vàng & Bitcoin →
      </Link>
    </div>
  )
}
