import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useParams } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import HomePage from './HomePage'

function ProductStub() {
  const { id } = useParams()
  return <p>trang sản phẩm {id}</p>
}

function renderHome() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/p/:id" element={<ProductStub />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn(async (url: string, _init?: RequestInit) => {
    if (url === '/api/products/top-drops') return new Response('[]', { status: 200 })
    if (url.startsWith('/api/market')) {
      return new Response(JSON.stringify({ quotes: [], spread_sjc_world: null, source: 'none' }), { status: 200 })
    }
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

afterEach(() => vi.unstubAllGlobals())

const LINK = 'https://tiki.vn/apple-iphone-17-pro-p278628812.html?spid=278630772'

describe('HomePage', () => {
  it('dán link rồi chuyển tới trang sản phẩm', async () => {
    const fn = mockFetch(201, { id: 7, status: 'pending' })
    renderHome()
    fireEvent.change(screen.getByPlaceholderText(/Dán link sản phẩm/), { target: { value: LINK } })
    fireEvent.click(screen.getByRole('button', { name: 'Xem giá' }))
    expect(await screen.findByText('trang sản phẩm 7')).toBeInTheDocument()
    const post = fn.mock.calls.find(([url]) => url === '/api/products')
    const init = post?.[1]
    expect(JSON.parse(String(init?.body))).toEqual({ url: LINK })
  })

  it('hiện lỗi API trả về', async () => {
    mockFetch(422, { detail: 'Link chưa được hỗ trợ. Hiện hỗ trợ: Tiki, CellphoneS, FPT Shop, Thế Giới Di Động.' })
    renderHome()
    fireEvent.change(screen.getByPlaceholderText(/Dán link sản phẩm/), { target: { value: 'https://shopee.vn/x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Xem giá' }))
    expect(await screen.findByText(/Link chưa được hỗ trợ/)).toBeInTheDocument()
  })

  it('nút Xem giá bị khóa khi chưa nhập', () => {
    mockFetch(200, {})
    renderHome()
    expect(screen.getByRole('button', { name: 'Xem giá' })).toBeDisabled()
  })

  it('liệt kê Shopee trong các sàn hỗ trợ', () => {
    renderHome()
    expect(screen.getByPlaceholderText(/Shopee/)).toBeInTheDocument()
  })
})
