import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { mockFetch } from '../test/fetch'
import { PRODUCT_3 } from '../test/fixtures'
import TopDrops from './TopDrops'

function renderDrops() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TopDrops />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('TopDrops', () => {
  it('hiện sản phẩm giảm mạnh', async () => {
    mockFetch({
      '/api/products/top-drops': [
        { product: { ...PRODUCT_3, current_price: 80000 }, previous_price: 100000, drop_percent: 20 },
      ],
    })
    renderDrops()
    expect(await screen.findByText('iPhone 17 Pro')).toBeInTheDocument()
    expect(screen.getByText('Giảm giá mạnh 24h')).toBeInTheDocument()
    expect(screen.getByText('-20%')).toBeInTheDocument()
    expect(screen.getByText('100.000 đ')).toBeInTheDocument()
    expect(screen.getByText('80.000 đ')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /iPhone 17 Pro/ })).toHaveAttribute('href', '/p/3')
  })

  it('danh sách rỗng', async () => {
    mockFetch({ '/api/products/top-drops': [] })
    renderDrops()
    expect(await screen.findByText('Chưa có sản phẩm nào giảm mạnh trong 24 giờ qua.')).toBeInTheDocument()
  })

  it('API lỗi thì ẩn cả mục', async () => {
    const fn = mockFetch({ '/api/products/top-drops': [500, { detail: 'x' }] })
    renderDrops()
    await vi.waitFor(() => expect(fn).toHaveBeenCalled())
    await new Promise((r) => setTimeout(r, 20))
    expect(screen.queryByText('Giảm giá mạnh 24h')).not.toBeInTheDocument()
  })
})
