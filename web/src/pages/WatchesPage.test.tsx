import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { calls, lastBody, mockFetch } from '../test/fetch'
import { ME, WATCH_3 } from '../test/fixtures'
import WatchesPage from './WatchesPage'

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <WatchesPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('WatchesPage', () => {
  it('hiện khoảng cách tới ngưỡng và tạm dừng', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [WATCH_3], 'PATCH /api/watches/11': { ...WATCH_3, is_active: false } })
    renderPage()
    expect(await screen.findByText('Còn 1.990.000 đ')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'iPhone 17 Pro' })).toHaveAttribute('href', '/p/3')
    fireEvent.click(screen.getByRole('button', { name: 'Tạm dừng' }))
    await waitFor(() => expect(lastBody('PATCH /api/watches/11')).toEqual({ is_active: false }))
  })

  it('sửa ngưỡng', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [WATCH_3], 'PATCH /api/watches/11': { ...WATCH_3, target_price: 29000000 } })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa ngưỡng' }))
    fireEvent.change(screen.getByLabelText('Ngưỡng mới'), { target: { value: '29.000.000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Lưu' }))
    await waitFor(() => expect(lastBody('PATCH /api/watches/11')).toEqual({ target_price: 29000000 }))
  })

  it('xóa sau khi xác nhận', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    mockFetch({ '/api/me': ME, '/api/watches': [WATCH_3], 'DELETE /api/watches/11': [204, null] })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Xóa' }))
    await waitFor(() => expect(calls('DELETE /api/watches/11')).toBe(1))
  })

  it('hiện trạng thái sản phẩm hỏng và tạm dừng', async () => {
    mockFetch({
      '/api/me': ME,
      '/api/watches': [{ ...WATCH_3, is_active: false, product: { ...WATCH_3.product, status: 'unavailable' } }],
    })
    renderPage()
    expect(await screen.findByText('Sản phẩm không còn bán trên sàn.')).toBeInTheDocument()
    expect(screen.getByText('Tạm dừng')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Bật lại' })).toBeInTheDocument()
  })

  it('danh sách rỗng', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [] })
    renderPage()
    expect(await screen.findByText(/Bạn chưa theo dõi sản phẩm nào/)).toBeInTheDocument()
  })

  it('chưa đăng nhập', async () => {
    mockFetch({ '/api/me': [401, { detail: 'Bạn cần đăng nhập.' }] })
    renderPage()
    expect(await screen.findByRole('link', { name: 'Đăng nhập để xem danh sách theo dõi' })).toBeInTheDocument()
  })

  it('Hủy bỏ giá đang gõ', async () => {
    mockFetch({ '/api/me': ME, '/api/watches': [WATCH_3] })
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Sửa ngưỡng' }))
    fireEvent.change(screen.getByLabelText('Ngưỡng mới'), { target: { value: '1.000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Hủy' }))
    fireEvent.click(screen.getByRole('button', { name: 'Sửa ngưỡng' }))
    expect(screen.getByLabelText('Ngưỡng mới')).toHaveValue('30.000.000')
  })
})
