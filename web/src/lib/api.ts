import type { components } from './api-types'

export type MarketResponse = components['schemas']['MarketResponse']
export type HistoryResponse = components['schemas']['HistoryResponse']
export type Quote = components['schemas']['Quote']
export type RangeKey = HistoryResponse['range']
export type ProductOut = components['schemas']['ProductOut']
export type ProductDetail = components['schemas']['ProductDetail']
export type ProductHistoryResponse = components['schemas']['ProductHistoryResponse']
export type ProductRangeKey = ProductHistoryResponse['range']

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
  return (await res.json()) as T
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

export function fetchProduct(id: number): Promise<ProductDetail> {
  return request<ProductDetail>(`/api/products/${id}`)
}

export function fetchProductHistory(id: number, range: ProductRangeKey): Promise<ProductHistoryResponse> {
  return request<ProductHistoryResponse>(`/api/products/${id}/history?range=${range}`)
}
