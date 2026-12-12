import { vi } from 'vitest'

type Reply = unknown | [number, unknown]
type Call = { key: string; body: unknown }

let recorded: Call[] = []

/** Giả fetch theo bảng route: khóa "METHOD /path" hoặc "/path" (GET). Giá trị là body (200) hoặc [status, body]. */
export function mockFetch(routes: Record<string, Reply>) {
  recorded = []
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const method = (init?.method ?? 'GET').toUpperCase()
    const path = url.split('?')[0]
    const key = `${method} ${path}`
    recorded.push({ key, body: init?.body ? JSON.parse(String(init.body)) : undefined })
    const reply = key in routes ? routes[key] : method === 'GET' ? routes[path] : undefined
    if (reply === undefined) return new Response(JSON.stringify({ detail: 'Not Found' }), { status: 404 })
    const [status, body] = Array.isArray(reply) && typeof reply[0] === 'number' && reply.length === 2
      ? (reply as [number, unknown])
      : [200, reply]
    if (status === 204 || body === null) return new Response(null, { status })
    return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

/** Số lần gọi theo khóa "METHOD /path". */
export function calls(key: string): number {
  return recorded.filter((c) => c.key === key).length
}

/** Body JSON của lần gọi gần nhất theo khóa "METHOD /path". */
export function lastBody(key: string): unknown {
  return [...recorded].reverse().find((c) => c.key === key)?.body
}
