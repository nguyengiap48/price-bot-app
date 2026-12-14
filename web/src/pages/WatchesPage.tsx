import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, deleteWatch, fetchWatches, updateWatch, type WatchOut, type WatchUpdate } from '../lib/api'
import { WATCHES_KEY, useMe } from '../lib/auth'
import { formatNumber, formatVnd, parseVndInput, targetGap } from '../lib/format'
import { shopName } from '../lib/shops'
import { STATUS_NOTICE } from '../lib/status'

function errorText(e: unknown): string {
  return e instanceof ApiError ? e.message : 'Có lỗi xảy ra, vui lòng thử lại.'
}

function WatchCard({ watch }: { watch: WatchOut }) {
  const queryClient = useQueryClient()
  const p = watch.product
  const [editing, setEditing] = useState(false)
  const currentTarget = watch.target_price != null ? formatNumber(watch.target_price) : ''
  const [price, setPrice] = useState(currentTarget)
  const [formError, setFormError] = useState<string | null>(null)
  const refresh = () => queryClient.invalidateQueries({ queryKey: WATCHES_KEY })
  const update = useMutation({
    mutationFn: (body: WatchUpdate) => updateWatch(watch.id, body),
    onSuccess: () => {
      setEditing(false)
      return refresh()
    },
  })
  const remove = useMutation({ mutationFn: () => deleteWatch(watch.id), onSuccess: refresh })

  // Mở/hủy sửa luôn quay về ngưỡng hiện tại, không giữ giá trị gõ dở
  const startEdit = () => {
    setPrice(currentTarget)
    setFormError(null)
    setEditing(true)
  }
  const cancelEdit = () => {
    setPrice(currentTarget)
    setFormError(null)
    setEditing(false)
  }

  const saveTarget = () => {
    setFormError(null)
    const trimmed = price.trim()
    const target = trimmed ? parseVndInput(trimmed) : null
    if (trimmed && target == null) {
      setFormError('Mức giá không hợp lệ.')
      return
    }
    update.mutate({ target_price: target })
  }
  const gap = targetGap(p.current_price, watch.target_price)
  const error = update.error ?? remove.error

  return (
    <li className="space-y-2 rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <Link to={`/p/${p.id}`} className="font-semibold text-slate-900 hover:underline">
            {p.title ?? `Sản phẩm #${p.id}`}
          </Link>
          <div className="text-sm text-slate-500">{shopName(p.shop)}</div>
        </div>
        {!watch.is_active && <span className="rounded bg-slate-200 px-2 py-0.5 text-xs text-slate-700">Tạm dừng</span>}
      </div>
      {STATUS_NOTICE[p.status] && <p className="rounded-lg bg-amber-50 p-2 text-sm text-amber-800">{STATUS_NOTICE[p.status]}</p>}
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-slate-700">
        <span>Giá hiện tại: <b>{p.current_price != null ? formatVnd(p.current_price) : '—'}</b></span>
        <span>{watch.target_price != null ? `Ngưỡng: ${formatVnd(watch.target_price)}` : 'Không đặt ngưỡng'}</span>
        {watch.notify_any_drop && <span>Báo khi giảm</span>}
        {gap && <span className="text-emerald-700">{gap}</span>}
      </div>
      {editing ? (
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-sm text-slate-600">
            Ngưỡng mới
            <input
              inputMode="numeric"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              className="mt-1 block rounded-md border border-slate-300 px-3 py-1.5"
            />
          </label>
          <button type="button" onClick={saveTarget} disabled={update.isPending} className="rounded-md bg-slate-900 px-3 py-1.5 text-sm text-white">
            Lưu
          </button>
          <button type="button" onClick={cancelEdit} className="rounded-md px-3 py-1.5 text-sm text-slate-600 hover:bg-slate-100">
            Hủy
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2 text-sm">
          <button type="button" onClick={startEdit} className="rounded-md border border-slate-300 px-3 py-1.5 hover:bg-slate-100">
            Sửa ngưỡng
          </button>
          <button
            type="button"
            onClick={() => update.mutate({ is_active: !watch.is_active })}
            disabled={update.isPending}
            className="rounded-md border border-slate-300 px-3 py-1.5 hover:bg-slate-100"
          >
            {watch.is_active ? 'Tạm dừng' : 'Bật lại'}
          </button>
          <button
            type="button"
            onClick={() => {
              if (window.confirm('Xóa theo dõi sản phẩm này?')) remove.mutate()
            }}
            disabled={remove.isPending}
            className="rounded-md border border-red-200 px-3 py-1.5 text-red-700 hover:bg-red-50"
          >
            Xóa
          </button>
        </div>
      )}
      {formError && <p className="text-sm text-red-700">{formError}</p>}
      {error && <p className="text-sm text-red-700">{errorText(error)}</p>}
    </li>
  )
}

export default function WatchesPage() {
  const me = useMe()
  const loggedIn = !!me.data
  const watches = useQuery({ queryKey: WATCHES_KEY, queryFn: fetchWatches, enabled: loggedIn })

  if (me.isPending) return <p className="text-slate-500">Đang tải…</p>
  if (!loggedIn) {
    return (
      <p className="rounded-lg bg-slate-100 p-4">
        <Link to="/login?next=/me/watches" className="text-sky-700 underline">
          Đăng nhập để xem danh sách theo dõi
        </Link>
      </p>
    )
  }
  if (watches.isPending) return <p className="text-slate-500">Đang tải…</p>
  if (watches.isError) return <p className="rounded-lg bg-red-50 p-4 text-red-700">{errorText(watches.error)}</p>

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-slate-900">Theo dõi của tôi</h1>
      {watches.data.length === 0 ? (
        <p className="rounded-lg bg-slate-100 p-4 text-slate-600">
          Bạn chưa theo dõi sản phẩm nào. Dán link sản phẩm ở <Link to="/" className="text-sky-700 underline">trang chủ</Link> để bắt đầu.
        </p>
      ) : (
        <ul className="space-y-3">
          {watches.data.map((w) => (
            <WatchCard key={w.id} watch={w} />
          ))}
        </ul>
      )}
    </div>
  )
}
