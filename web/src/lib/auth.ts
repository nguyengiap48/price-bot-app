import { useQuery } from '@tanstack/react-query'
import { fetchMe } from './api'

export const ME_KEY = ['me'] as const
export const WATCHES_KEY = ['watches'] as const
const DEFAULT_NEXT = '/me/watches'

/** Người dùng đang đăng nhập (null nếu chưa). */
export function useMe() {
  return useQuery({ queryKey: ME_KEY, queryFn: fetchMe, staleTime: 60_000, retry: false })
}

/** Chỉ cho chuyển hướng tới đường dẫn nội bộ (chặn "//host", "/\\host", "https://..."). */
export function safeNext(next: string | null): string {
  if (!next || !next.startsWith('/') || next.startsWith('//') || next.startsWith('/\\')) return DEFAULT_NEXT
  return next
}
