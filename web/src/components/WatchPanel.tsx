import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, createWatch, fetchWatches, type ProductOut, type WatchOut } from '../lib/api'
import { WATCHES_KEY, useMe } from '../lib/auth'
import { formatNumber, parseVndInput } from '../lib/format'

/** Khung "Theo dõi giá" trên trang sản phẩm. */
export default function WatchPanel({ product }: { product: ProductOut }) {
  const me = useMe()
  const loggedIn = !!me.data
  const watches = useQuery({ queryKey: WATCHES_KEY, queryFn: fetchWatches, enabled: loggedIn })
  // Ở cha: form được dựng lại khi danh sách watch tải lại sau khi lưu, thông báo vẫn còn.
  // Ghi theo id sản phẩm: chuyển sang sản phẩm khác thì không mang thông báo theo.
  const [savedFor, setSavedFor] = useState<number | null>(null)

  if (me.isPending) return null
  if (!loggedIn) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-4">
        <Link to={`/login?next=/p/${product.id}`} className="text-sm font-medium text-sky-700 underline">
          Đăng nhập để theo dõi giá
        </Link>
      </section>
    )
  }
  if (watches.isPending) return null
  const existing = watches.data?.find((w) => w.product_id === product.id)
  // key: dựng lại form (và giá trị điền sẵn) khi watch của sản phẩm thay đổi
  const formKey = existing
    ? `${product.id}-${existing.id}-${existing.target_price}-${existing.notify_any_drop}-${existing.is_active}`
    : `${product.id}-new`
  return (
    <WatchForm
      key={formKey}
      product={product}
      existing={existing}
      saved={savedFor === product.id}
      onSaved={(v) => setSavedFor(v ? product.id : null)}
    />
  )
}

function WatchForm({
  product,
  existing,
  saved,
  onSaved,
}: {
  product: ProductOut
  existing: WatchOut | undefined
  saved: boolean
  onSaved: (v: boolean) => void
}) {
  const queryClient = useQueryClient()
  const [price, setPrice] = useState(existing?.target_price != null ? formatNumber(existing.target_price) : '')
  const [anyDrop, setAnyDrop] = useState(existing?.notify_any_drop ?? false)
  const [formError, setFormError] = useState<string | null>(null)
  const save = useMutation({
    mutationFn: createWatch,
    onSuccess: () => {
      onSaved(true)
      return queryClient.invalidateQueries({ queryKey: WATCHES_KEY })
    },
  })

  const submit = (e: FormEvent) => {
    e.preventDefault()
    setFormError(null)
    onSaved(false)
    save.reset()
    const trimmed = price.trim()
    const target = trimmed ? parseVndInput(trimmed) : null
    if (trimmed && target == null) {
      setFormError('Mức giá không hợp lệ.')
      return
    }
    if (target == null && !anyDrop) {
      setFormError('Hãy nhập mức giá hoặc chọn báo khi giá giảm.')
      return
    }
    save.mutate({ product_id: product.id, target_price: target, notify_any_drop: anyDrop })
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="font-semibold text-slate-900">Theo dõi giá</h2>
        {existing && (
          <Link to="/me/watches" className="text-sm text-sky-700 underline">
            Quản lý
          </Link>
        )}
      </div>
      {existing && !existing.is_active && (
        <p className="mb-3 rounded-lg bg-slate-100 p-2 text-sm text-slate-700">
          Theo dõi đang tạm dừng. Lưu lại sẽ bật lại theo dõi.
        </p>
      )}
      <form onSubmit={submit} className="flex flex-col gap-3 sm:flex-row sm:items-end">
        <label className="block flex-1 text-sm text-slate-600">
          Báo khi giá ≤
          <input
            inputMode="numeric"
            placeholder="vd 30.000.000"
            value={price}
            onChange={(e) => setPrice(e.target.value)}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2"
          />
        </label>
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={anyDrop} onChange={(e) => setAnyDrop(e.target.checked)} />
          Báo mỗi khi giá giảm từ 1%
        </label>
        <button type="submit" disabled={save.isPending} className="rounded-md bg-slate-900 px-4 py-2 text-sm text-white disabled:opacity-50">
          {!existing ? 'Theo dõi giá' : existing.is_active ? 'Cập nhật' : 'Bật lại & lưu'}
        </button>
      </form>
      {formError && <p className="mt-2 text-sm text-red-700">{formError}</p>}
      {save.isError && (
        <p className="mt-2 text-sm text-red-700">
          {save.error instanceof ApiError ? save.error.message : 'Có lỗi xảy ra, vui lòng thử lại.'}
        </p>
      )}
      {saved && <p className="mt-2 text-sm text-emerald-700">Đã lưu theo dõi.</p>}
    </section>
  )
}
