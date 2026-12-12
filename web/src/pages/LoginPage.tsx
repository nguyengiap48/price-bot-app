import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useState, type FormEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import TelegramLoginButton from '../components/TelegramLoginButton'
import { ApiError, devLogin, fetchAuthConfig, loginTelegram, type MeOut } from '../lib/api'
import { ME_KEY, WATCHES_KEY, safeNext } from '../lib/auth'

export default function LoginPage() {
  const config = useQuery({ queryKey: ['auth-config'], queryFn: fetchAuthConfig, staleTime: Infinity })
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [chatId, setChatId] = useState('')

  const onSuccess = (me: MeOut) => {
    queryClient.setQueryData(ME_KEY, me)
    queryClient.removeQueries({ queryKey: WATCHES_KEY })
    navigate(safeNext(params.get('next')))
  }
  const telegram = useMutation({ mutationFn: loginTelegram, onSuccess })
  const dev = useMutation({ mutationFn: devLogin, onSuccess })
  const { mutate: telegramLogin } = telegram
  const onTelegramAuth = useCallback((user: Record<string, unknown>) => telegramLogin(user), [telegramLogin])

  const submitDev = (e: FormEvent) => {
    e.preventDefault()
    const id = Number(chatId.trim())
    if (Number.isInteger(id) && id > 0) dev.mutate(id)
  }

  const error = telegram.error ?? dev.error
  if (config.isPending) return <p className="text-slate-500">Đang tải…</p>
  if (config.isError) return <p className="rounded-lg bg-red-50 p-4 text-red-700">Không tải được dữ liệu</p>

  return (
    <div className="mx-auto max-w-md space-y-6 rounded-xl border border-slate-200 bg-white p-6">
      <h1 className="text-xl font-bold text-slate-900">Đăng nhập</h1>
      <p className="text-sm text-slate-600">Đăng nhập bằng Telegram để đặt cảnh báo giá. Bot sẽ nhắn tin cho bạn khi giá chạm mức mong muốn.</p>
      {config.data.bot_username ? (
        <TelegramLoginButton botUsername={config.data.bot_username} onAuth={onTelegramAuth} />
      ) : (
        <p className="rounded-lg bg-slate-100 p-3 text-sm text-slate-600">Chưa cấu hình đăng nhập Telegram.</p>
      )}
      {config.data.dev_login && (
        <form onSubmit={submitDev} className="space-y-2 border-t border-slate-200 pt-4">
          <div className="text-sm font-semibold text-slate-700">Đăng nhập thử (dev)</div>
          <label className="block text-sm text-slate-600">
            Telegram chat_id
            <input
              inputMode="numeric"
              value={chatId}
              onChange={(e) => setChatId(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2"
            />
          </label>
          <button type="submit" disabled={dev.isPending} className="rounded-md bg-slate-900 px-4 py-2 text-sm text-white disabled:opacity-50">
            Đăng nhập thử
          </button>
        </form>
      )}
      {error && (
        <p className="rounded-lg bg-red-50 p-3 text-sm text-red-700">
          {error instanceof ApiError ? error.message : 'Có lỗi xảy ra, vui lòng thử lại.'}
        </p>
      )}
    </div>
  )
}
