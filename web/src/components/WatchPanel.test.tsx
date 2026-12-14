import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { calls, lastBody, mockFetch } from '../test/fetch'
import { ME, PRODUCT_3, WATCH_3 } from '../test/fixtures'
import WatchPanel from './WatchPanel'

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <WatchPanel product={PRODUCT_3} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('WatchPanel', () => {
  it('chưa đăng nhập thì mời đăng nhập', async () => {
    mockFetch({ '/api/me': [401, { detail: 'Bạn cần đăng nhập.' }] })
    renderPanel()
    expect(await screen.findByRole('link', { name: 'Đăng nhập để theo dõi giá' })).toHaveAttribute('href', '/login?next=/p/3')
  })

  it('gửi ngưỡng đã chuẩn hóa', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [], 'POST /api/watches': [201, WATCH_3] })
    renderPanel()
    fireEvent.change(await screen.findByLabelText('Báo khi giá ≤'), { target: { value: '30.000.000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Theo dõi giá' }))
    expect(await screen.findByText('Đã lưu theo dõi.')).toBeInTheDocument()
    expect(lastBody('POST /api/watches')).toEqual({ product_id: 3, target_price: 30000000, notify_any_drop: false })
  })

  it('vẫn báo đã lưu sau khi danh sách tải lại', async () => {
    let created = false
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url === '/api/me') return new Response(JSON.stringify(ME), { status: 200 })
        if (init?.method === 'POST') {
          created = true
          return new Response(JSON.stringify(WATCH_3), { status: 201 })
        }
        return new Response(JSON.stringify(created ? [WATCH_3] : []), { status: 200 })
      }),
    )
    renderPanel()
    fireEvent.change(await screen.findByLabelText('Báo khi giá ≤'), { target: { value: '30.000.000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Theo dõi giá' }))
    expect(await screen.findByRole('button', { name: 'Cập nhật' })).toBeInTheDocument()
    expect(screen.getByText('Đã lưu theo dõi.')).toBeInTheDocument()
  })

  it('không có điều kiện thì không gửi', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [] })
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'Theo dõi giá' }))
    expect(screen.getByText('Hãy nhập mức giá hoặc chọn báo khi giá giảm.')).toBeInTheDocument()
    expect(calls('POST /api/watches')).toBe(0)
  })

  it('số sai thì báo', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [] })
    renderPanel()
    fireEvent.change(await screen.findByLabelText('Báo khi giá ≤'), { target: { value: 'abc' } })
    fireEvent.click(screen.getByRole('button', { name: 'Theo dõi giá' }))
    expect(screen.getByText('Mức giá không hợp lệ.')).toBeInTheDocument()
  })

  it('đã theo dõi thì điền sẵn và cho cập nhật', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [WATCH_3] })
    renderPanel()
    expect(await screen.findByRole('button', { name: 'Cập nhật' })).toBeInTheDocument()
    expect(screen.getByLabelText('Báo khi giá ≤')).toHaveValue('30.000.000')
    expect(screen.getByRole('link', { name: 'Quản lý' })).toHaveAttribute('href', '/me/watches')
  })

  it('hiện tạm dừng', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [{ ...WATCH_3, is_active: false }] })
    renderPanel()
    expect(await screen.findByText('Theo dõi đang tạm dừng. Lưu lại sẽ bật lại theo dõi.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Bật lại & lưu' })).toBeInTheDocument()
  })

  it('đổi sản phẩm không mang thông báo đã lưu', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [], 'POST /api/watches': [201, WATCH_3] })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    const view = (product: typeof PRODUCT_3) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <WatchPanel product={product} />
        </MemoryRouter>
      </QueryClientProvider>
    )
    const { rerender } = render(view(PRODUCT_3))
    fireEvent.change(await screen.findByLabelText('Báo khi giá ≤'), { target: { value: '30.000.000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Theo dõi giá' }))
    expect(await screen.findByText('Đã lưu theo dõi.')).toBeInTheDocument()
    rerender(view({ ...PRODUCT_3, id: 4 }))
    expect(screen.queryByText('Đã lưu theo dõi.')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Báo khi giá ≤')).toHaveValue('')
  })
})
