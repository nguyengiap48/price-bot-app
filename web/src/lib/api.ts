import type { components } from './api-types'

export type MarketResponse = components['schemas']['MarketResponse']
export type HistoryResponse = components['schemas']['HistoryResponse']
export type Quote = components['schemas']['Quote']
export type RangeKey = HistoryResponse['range']
export type ProductOut = components['schemas']['ProductOut']
export type ProductDetail = components['schemas']['ProductDetail']
export type PriceLabel = ProductDetail['price_label']
export type ProductDrop = components['schemas']['ProductDrop']
export type ProductHistoryResponse = components['schemas']['ProductHistoryResponse']
export type ProductRangeKey = ProductHistoryResponse['range']
export type MeOut = components['schemas']['MeOut']
export type AuthConfig = components['schemas']['AuthConfig']
export type WatchOut = components['schemas']['WatchOut']
export type WatchCreate = components['schemas']['WatchCreate']
export type WatchUpdate = components['schemas']['WatchUpdate']

const GENERIC_ERROR = 'Có lỗi xảy ra, vui lòng thử lại.'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, { ...init, headers: { Accept: 'application/json', ...(init?.headers ?? {}) } })
  if (!res.ok) {
    let message = GENERIC_ERROR
    try {
      const body = (await res.json()) as { detail?: unknown }
      if (typeof body.detail === 'string') message = body.detail
    } catch {
      // thân phản hồi không phải JSON: giữ thông báo chung
    }
    throw new ApiError(res.status, message)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

function jsonBody(method: string, body: unknown): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
}

export function fetchMarket(): Promise<MarketResponse> {
  return request<MarketResponse>('/api/market')
}

export function fetchHistory(symbol: string, range: RangeKey): Promise<HistoryResponse> {
  return request<HistoryResponse>(`/api/market/${encodeURIComponent(symbol)}/history?range=${range}`)
}

export function addProduct(url: string): Promise<ProductOut> {
  return request<ProductOut>('/api/products', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  })
}

export function fetchTopDrops(): Promise<ProductDrop[]> {
  return request<ProductDrop[]>('/api/products/top-drops')
}

export function fetchProduct(id: number): Promise<ProductDetail> {
  return request<ProductDetail>(`/api/products/${id}`)
}

export function fetchProductHistory(id: number, range: ProductRangeKey): Promise<ProductHistoryResponse> {
  return request<ProductHistoryResponse>(`/api/products/${id}/history?range=${range}`)
}

export function fetchAuthConfig(): Promise<AuthConfig> {
  return request<AuthConfig>('/api/auth/config')
}

/** Người dùng hiện tại; chưa đăng nhập (401) → null. */
export async function fetchMe(): Promise<MeOut | null> {
  try {
    return await request<MeOut>('/api/me')
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) return null
    throw e
  }
}

export function loginTelegram(data: Record<string, unknown>): Promise<MeOut> {
  return request<MeOut>('/api/auth/telegram', jsonBody('POST', data))
}

export function devLogin(chatId: number): Promise<MeOut> {
  return request<MeOut>('/api/auth/dev-login', jsonBody('POST', { chat_id: chatId }))
}

export function logout(): Promise<void> {
  return request<void>('/api/auth/logout', { method: 'POST' })
}

export function fetchWatches(): Promise<WatchOut[]> {
  return request<WatchOut[]>('/api/watches')
}

export function createWatch(body: WatchCreate): Promise<WatchOut> {
  return request<WatchOut>('/api/watches', jsonBody('POST', body))
}

export function updateWatch(id: number, body: WatchUpdate): Promise<WatchOut> {
  return request<WatchOut>(`/api/watches/${id}`, jsonBody('PATCH', body))
}

export function deleteWatch(id: number): Promise<void> {
  return request<void>(`/api/watches/${id}`, { method: 'DELETE' })
}
