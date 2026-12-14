import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { mockFetch } from '../test/fetch'
import { ME } from '../test/fixtures'
import Layout from './Layout'

function renderLayout() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<p>nội dung</p>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe('Layout', () => {
  it('đăng xuất thành công', async () => {
    mockFetch({ '/api/me': ME, 'POST /api/auth/logout': [204, null] })
    renderLayout()
    fireEvent.click(await screen.findByRole('button', { name: 'Đăng xuất' }))
    expect(await screen.findByRole('link', { name: 'Đăng nhập' })).toBeInTheDocument()
  })

  it('đăng xuất lỗi thì vẫn đăng nhập và báo lỗi', async () => {
    mockFetch({ '/api/me': ME, 'POST /api/auth/logout': [500, { detail: 'x' }] })
    renderLayout()
    fireEvent.click(await screen.findByRole('button', { name: 'Đăng xuất' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Đăng xuất không thành công, vui lòng thử lại.')
    expect(screen.getByText('An')).toBeInTheDocument()
  })
})
