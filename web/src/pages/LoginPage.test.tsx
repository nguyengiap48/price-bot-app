import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { safeNext } from '../lib/auth'
import { lastBody, mockFetch } from '../test/fetch'
import LoginPage from './LoginPage'

function ProductStub() {
  return <p>trang sản phẩm {useParams().id}</p>
}

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/p/:id" element={<ProductStub />} />
          <Route path="/me/watches" element={<p>danh sách theo dõi</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('LoginPage', () => {
  it('đăng nhập thử rồi chuyển tới trang next', async () => {
    mockFetch({
      '/api/auth/config': { bot_username: null, dev_login: true },
      'POST /api/auth/dev-login': { chat_id: 7, username: null, first_name: 'Dev', photo_url: null },
    })
    renderAt('/login?next=/p/3')
    fireEvent.change(await screen.findByLabelText('Telegram chat_id'), { target: { value: '7' } })
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập thử' }))
    expect(await screen.findByText('trang sản phẩm 3')).toBeInTheDocument()
    expect(lastBody('POST /api/auth/dev-login')).toEqual({ chat_id: 7 })
  })

  it('không cấu hình bot thì báo', async () => {
    mockFetch({ '/api/auth/config': { bot_username: null, dev_login: false } })
    renderAt('/login')
    expect(await screen.findByText('Chưa cấu hình đăng nhập Telegram.')).toBeInTheDocument()
    expect(screen.queryByLabelText('Telegram chat_id')).not.toBeInTheDocument()
  })

  it('có bot thì chèn widget Telegram xin quyền nhắn tin', async () => {
    mockFetch({ '/api/auth/config': { bot_username: 'pricebot_test_bot', dev_login: false } })
    const { container } = renderAt('/login')
    await waitFor(() => expect(container.querySelector('script[data-telegram-login]')).not.toBeNull())
    const s = container.querySelector('script[data-telegram-login]')!
    expect(s.getAttribute('data-telegram-login')).toBe('pricebot_test_bot')
    expect(s.getAttribute('data-request-access')).toBe('write')
  })

  it('đăng nhập thử lỗi thì hiện thông báo', async () => {
    mockFetch({
      '/api/auth/config': { bot_username: null, dev_login: true },
      'POST /api/auth/dev-login': [429, { detail: 'Bạn đăng nhập quá nhiều lần, vui lòng thử lại sau ít phút.' }],
    })
    renderAt('/login')
    fireEvent.change(await screen.findByLabelText('Telegram chat_id'), { target: { value: '7' } })
    fireEvent.click(screen.getByRole('button', { name: 'Đăng nhập thử' }))
    expect(await screen.findByText('Bạn đăng nhập quá nhiều lần, vui lòng thử lại sau ít phút.')).toBeInTheDocument()
  })
})

describe('safeNext', () => {
  it('chặn chuyển hướng ra ngoài', () => {
    expect(safeNext('/p/3')).toBe('/p/3')
    expect(safeNext('//evil.com')).toBe('/me/watches')
    expect(safeNext('/\\evil.com')).toBe('/me/watches')
    expect(safeNext('https://evil.com')).toBe('/me/watches')
    expect(safeNext(null)).toBe('/me/watches')
  })
})
