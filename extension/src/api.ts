import type { AgentApi, AgentConfig, AgentJob } from './agentLoop'
import type { Settings } from './storage'

export function httpApi(settings: Settings): AgentApi {
  async function post<T>(path: string, body?: unknown): Promise<T> {
    if (!settings.apiBase || !settings.token) throw new Error('Chưa cấu hình URL API và token (trang Tùy chọn)')
    const res = await fetch(`${settings.apiBase}/api/agent${path}`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${settings.token}`, 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    if (!res.ok) throw new Error(`${res.status} ${(await res.text()).slice(0, 200)}`)
    return (await res.json()) as T
  }
  return {
    heartbeat: (b) => post<AgentConfig>('/heartbeat', b),
    claim: async () => (await post<{ job: AgentJob | null }>('/jobs/claim')).job,
    result: async (b) => {
      await post('/jobs/result', b)
    },
  }
}
