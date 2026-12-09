import type { components } from './api-types'

export type MarketResponse = components['schemas']['MarketResponse']
export type HistoryResponse = components['schemas']['HistoryResponse']
export type Quote = components['schemas']['Quote']
export type RangeKey = HistoryResponse['range']

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url, { headers: { Accept: 'application/json' } })
  if (!res.ok) {
    throw new Error(`Yêu cầu ${url} thất bại: HTTP ${res.status}`)
  }
  return (await res.json()) as T
}

export function fetchMarket(): Promise<MarketResponse> {
  return getJson<MarketResponse>('/api/market')
}

export function fetchHistory(symbol: string, range: RangeKey): Promise<HistoryResponse> {
  return getJson<HistoryResponse>(`/api/market/${encodeURIComponent(symbol)}/history?range=${range}`)
}
