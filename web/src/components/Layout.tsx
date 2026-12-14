import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, NavLink, Outlet } from 'react-router-dom'
import { logout } from '../lib/api'
import { ME_KEY, WATCHES_KEY, useMe } from '../lib/auth'

export default function Layout() {
  const link = ({ isActive }: { isActive: boolean }) =>
    `rounded-md px-3 py-1.5 text-sm ${isActive ? 'bg-slate-900 text-white' : 'text-slate-700 hover:bg-slate-100'}`
  const me = useMe()
  const queryClient = useQueryClient()
  const [logoutFailed, setLogoutFailed] = useState(false)
  const signOut = async () => {
    setLogoutFailed(false)
    try {
      await logout()
    } catch {
      // Cookie có thể vẫn còn hiệu lực: giữ trạng thái đăng nhập và báo lỗi thay vì giả vờ đã đăng xuất
      setLogoutFailed(true)
      return
    }
    queryClient.setQueryData(ME_KEY, null)
    queryClient.removeQueries({ queryKey: WATCHES_KEY })
  }
  const user = me.data
  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-2 px-4 py-3">
          <span className="text-lg font-bold text-slate-900">Price Bot</span>
          <nav className="flex flex-wrap gap-1">
            <NavLink to="/" end className={link}>
              Trang chủ
            </NavLink>
            <NavLink to="/market" className={link}>
              Thị trường
            </NavLink>
            <NavLink to="/me/watches" className={link}>
              Theo dõi của tôi
            </NavLink>
          </nav>
          <div className="flex items-center gap-2 text-sm">
            {user ? (
              <>
                <span className="text-slate-700">{user.first_name ?? user.username ?? user.chat_id}</span>
                <button type="button" onClick={signOut} className="rounded-md px-3 py-1.5 text-slate-600 hover:bg-slate-100">
                  Đăng xuất
                </button>
              </>
            ) : (
              <Link to="/login" className="rounded-md px-3 py-1.5 text-sky-700 hover:bg-slate-100">
                Đăng nhập
              </Link>
            )}
          </div>
        </div>
      </header>
      {logoutFailed && (
        <p role="alert" className="mx-auto mt-3 max-w-5xl rounded-lg bg-red-50 px-4 py-2 text-sm text-red-700">
          Đăng xuất không thành công, vui lòng thử lại.
        </p>
      )}
      <main className="mx-auto max-w-5xl px-4 py-6">
        <Outlet />
      </main>
    </div>
  )
}
