import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import ProductPage from './ProductPage'

vi.mock('recharts', async (importOriginal) => {
  const mod = await importOriginal<typeof import('recharts')>()
  return {
    ...mod,
    ResponsiveContainer: ({ children }: { children: ReactNode }) => <div style={{ width: 800, height: 300 }}>{children}</div>,
  }
})

const BASE = {
  id: 3,
  shop: 'fptshop',
  url: 'https://fptshop.com.vn/dien-thoai/iphone-17-pro',
  title: 'iPhone 17 Pro',
  image_url: null,
  current_price: 31990000,
  list_price: 34990000,
  in_stock: true,
  status: 'active',
  variant_label: null,
  last_checked_at: '2026-12-10T00:00:00Z',
  stats: { min_30d: 30000000, max_30d: 32000000, min_90d: null, max_90d: null },
  price_label: 'insufficient_data',
}

function mockFetch(product: unknown, status = 200) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      if (url === '/api/me') return new Response(JSON.stringify({ detail: 'Bạn cần đăng nhập.' }), { status: 401 })
      const body = url.includes('/history')
        ? { product_id: 3, range: '30d', points: [{ t: '2026-12-09T00:00:00Z', price: 31990000 }] }
        : product
      return new Response(JSON.stringify(body), { status: url.includes('/history') ? 200 : status })
    }),
  )
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/p/3']}>
        <Routes>
          <Route path="/p/:id" element={<ProductPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('ProductPage', () => {
  it('hiện giá, giá niêm yết và thống kê', async () => {
    mockFetch(BASE)
    renderPage()
    expect(await screen.findByText('iPhone 17 Pro')).toBeInTheDocument()
    expect(screen.getByText('31.990.000 đ')).toBeInTheDocument()
    expect(screen.getByText('34.990.000 đ')).toBeInTheDocument()
    expect(screen.getByText('30.000.000 đ')).toBeInTheDocument()
    expect(screen.getAllByText('FPT Shop').length).toBeGreaterThan(0)
    expect(screen.getByText('Còn hàng')).toBeInTheDocument()
  })

  it('hiện đang lấy giá khi pending', async () => {
    mockFetch({ ...BASE, status: 'pending', title: null, current_price: null, list_price: null })
    renderPage()
    expect(await screen.findByText('Đang lấy giá…')).toBeInTheDocument()
  })

  it('báo sàn lỗi khi broken', async () => {
    mockFetch({ ...BASE, status: 'broken' })
    renderPage()
    expect(await screen.findByText('Sàn đang thay đổi giao diện, giá có thể chưa cập nhật.')).toBeInTheDocument()
  })

  it('báo không tìm thấy khi 404', async () => {
    mockFetch({ detail: 'Không tìm thấy sản phẩm' }, 404)
    renderPage()
    expect(await screen.findByText('Không tìm thấy sản phẩm')).toBeInTheDocument()
  })
  it('Shopee: ghi rõ giá sau voucher, giá shop và mã đã áp', async () => {
    mockFetch({
      ...BASE, shop: 'shopee', url: 'https://shopee.vn/product/1/2', current_price: 139000, list_price: 200000,
      pre_voucher_price: 144000, last_checked_at: '2026-12-10T00:00:00Z', agent_stale: false,
      voucher_info: { shop_voucher: { code: 'NV9S3432', discount: 5000 }, platform_voucher: null },
    })
    renderPage()
    expect(await screen.findByText('Giá sau voucher (voucher công khai)')).toBeInTheDocument()
    expect(screen.getByText(/Giá shop: 144\.000 đ/)).toBeInTheDocument()
    expect(screen.getByText(/NV9S3432/)).toBeInTheDocument()
    expect(screen.queryByText(/Máy đọc Shopee đang tạm gián đoạn/)).not.toBeInTheDocument()
  })

  it('Shopee: cảnh báo khi server báo máy đọc gián đoạn', async () => {
    mockFetch({ ...BASE, shop: 'shopee', pre_voucher_price: 144000, voucher_info: null, agent_stale: true,
      last_checked_at: new Date().toISOString() })
    renderPage()
    expect(await screen.findByText('Máy đọc Shopee đang tạm gián đoạn — giá có thể chưa mới')).toBeInTheDocument()
  })

  it('sàn khác không có ghi chú voucher', async () => {
    mockFetch(BASE)
    renderPage()
    await screen.findByText('iPhone 17 Pro')
    expect(screen.queryByText(/voucher/)).not.toBeInTheDocument()
  })

  it('hiện nhãn giá', async () => {
    mockFetch(BASE)
    renderPage()
    expect(await screen.findByText('Chưa đủ dữ liệu')).toBeInTheDocument()
  })
})
