import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import MarketPage from './MarketPage'

vi.mock('recharts', async (importOriginal) => {
  const mod = await importOriginal<typeof import('recharts')>()
  return {
    ...mod,
    ResponsiveContainer: ({ children }: { children: ReactNode }) => (
      <div style={{ width: 800, height: 300 }}>{children}</div>
    ),
  }
})

const MARKET = {
  quotes: [
    { symbol: 'vang_sjc', name: 'Vàng SJC (VN)', buy_price: 118000000, sell_price: 120000000, unit: 'VND/lượng' },
    { symbol: 'xau_vnd', name: 'Vàng Thế Giới quy đổi', buy_price: 100000000, sell_price: 100000000, unit: 'VND/lượng' },
  ],
  spread_sjc_world: 20000000,
  source: 'cache',
}
const HISTORY = { symbol: 'vang_sjc', range: '7d', points: [] }

function mockFetch(market: unknown, status = 200) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      const body = url.includes('/history') ? HISTORY : market
      return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
    }),
  )
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <MarketPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('MarketPage', () => {
  it('hiển thị giá và chênh lệch SJC − thế giới', async () => {
    mockFetch(MARKET)
    renderPage()
    expect(await screen.findByText('120.000.000 đ')).toBeInTheDocument()
    expect(screen.getByText('Chênh lệch SJC − Thế giới')).toBeInTheDocument()
    expect(screen.getByText('+20.000.000 đ')).toBeInTheDocument()
  })

  it('hiển thị trạng thái trống khi chưa có dữ liệu', async () => {
    mockFetch({ quotes: [], spread_sjc_world: null, source: 'none' })
    renderPage()
    expect(await screen.findByText('Chưa có dữ liệu giá')).toBeInTheDocument()
    expect(screen.queryByText('Chênh lệch SJC − Thế giới')).not.toBeInTheDocument()
  })

  it('báo lỗi khi API trả 500', async () => {
    mockFetch({ detail: 'boom' }, 500)
    renderPage()
    expect(await screen.findByText('Không tải được dữ liệu')).toBeInTheDocument()
  })
})
