import type { AgentState, StateStore } from './agentLoop'

export type Settings = { apiBase: string; token: string }
const DEFAULT_STATE: AgentState = { status: 'ok', lastError: null, lastClaimAt: null, pagesLeft: null, captureFailures: 0 }

export async function getSettings(): Promise<Settings> {
  const s = await chrome.storage.local.get(['apiBase', 'token'])
  return { apiBase: String(s.apiBase ?? '').replace(/\/+$/, ''), token: String(s.token ?? '') }
}

export const chromeState: StateStore = {
  async get() {
    const { agentState } = await chrome.storage.local.get('agentState')
    return { ...DEFAULT_STATE, ...(agentState as Partial<AgentState> | undefined) }
  },
  async set(patch) {
    const current = await chromeState.get()
    await chrome.storage.local.set({ agentState: { ...current, ...patch } })
  },
}
