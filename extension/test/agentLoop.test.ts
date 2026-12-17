import { beforeEach, describe, expect, it, vi } from 'vitest'
import { type AgentApi, type AgentJob, type AgentState, type LoopDeps, resume, runOnce, type StateStore, type TabDriver } from '../src/agentLoop'
import voucherFx from './fixtures/get_pc_voucher.json'

const JOB: AgentJob = { id: 'product.1.1.sig', kind: 'product', url: 'https://shopee.vn/product/1541796848/52157713787', product_id: 1, item_id: '52157713787' }

function memoryState(init: Partial<AgentState> = {}): StateStore & { value: AgentState } {
  const store = {
    value: { status: 'ok', lastError: null, lastClaimAt: null, pagesLeft: null, captureFailures: 0, ...init } as AgentState,
    async get() { return { ...store.value } },
    async set(patch: Partial<AgentState>) { store.value = { ...store.value, ...patch } },
  }
  return store
}

let api: AgentApi & { heartbeat: ReturnType<typeof vi.fn>; claim: ReturnType<typeof vi.fn>; result: ReturnType<typeof vi.fn> }
let tabs: TabDriver & { openAndCapture: ReturnType<typeof vi.fn> }

function deps(state: StateStore, now = 1_000_000): LoopDeps {
  return { api, tabs, state, now: () => now, version: '0.1.0' }
}

beforeEach(() => {
  api = {
    heartbeat: vi.fn(async () => ({ min_page_gap_seconds: 20, pages_left_today: 100 })),
    claim: vi.fn(async () => JOB),
    result: vi.fn(async () => undefined),
  }
  tabs = { openAndCapture: vi.fn(async () => ({ finalUrl: JOB.url, body: voucherFx })) }
})

describe('runOnce', () => {
  it('paused state sends heartbeat paused and never claims', async () => {
    const st = memoryState({ status: 'paused' })
    expect(await runOnce(deps(st))).toBe('paused')
    expect(api.heartbeat).toHaveBeenCalledWith({ version: '0.1.0', status: 'paused', detail: null })
    expect(api.claim).not.toHaveBeenCalled()
  })

  it('blocked state (captcha) sends heartbeat captcha and never claims until resume()', async () => {
    const st = memoryState({ status: 'captcha' })
    expect(await runOnce(deps(st))).toBe('blocked')
    expect(api.heartbeat.mock.calls[0][0].status).toBe('captcha')
    expect(api.claim).not.toHaveBeenCalled()
    await resume(st)
    expect(await runOnce(deps(st))).toBe('done')
    expect(api.claim).toHaveBeenCalledTimes(1)
  })

  it('ok → claim null → idle', async () => {
    api.claim.mockResolvedValueOnce(null)
    expect(await runOnce(deps(memoryState()))).toBe('idle')
    expect(tabs.openAndCapture).not.toHaveBeenCalled()
  })

  it('respects min gap and daily budget before claiming', async () => {
    expect(await runOnce(deps(memoryState({ lastClaimAt: 1_000_000 - 5_000 })))).toBe('idle')
    api.heartbeat.mockResolvedValueOnce({ min_page_gap_seconds: 20, pages_left_today: 0 })
    expect(await runOnce(deps(memoryState()))).toBe('idle')
    expect(api.claim).not.toHaveBeenCalled()
  })

  it('ok → job → capture body maps ok → result ok with data → done', async () => {
    const st = memoryState()
    expect(await runOnce(deps(st))).toBe('done')
    expect(tabs.openAndCapture).toHaveBeenCalledWith(JOB.url, JOB.item_id, 30_000)
    const body = api.result.mock.calls[0][0]
    expect(body.job_id).toBe(JOB.id)
    expect(body.ok).toBe(true)
    expect(body.data.price).toBe(139000)
    expect(st.value.lastClaimAt).toBe(1_000_000)
  })

  it('capture finalUrl is verify page → result captcha, state becomes captcha → blocked', async () => {
    tabs.openAndCapture.mockResolvedValueOnce({ finalUrl: 'https://shopee.vn/verify/traffic', body: null })
    const st = memoryState()
    expect(await runOnce(deps(st))).toBe('blocked')
    expect(api.result).toHaveBeenCalledWith({ job_id: JOB.id, ok: false, error: 'captcha' })
    expect(st.value.status).toBe('captcha')
  })

  it('blocked get_pc body → result captcha → blocked', async () => {
    tabs.openAndCapture.mockResolvedValueOnce({ finalUrl: JOB.url, body: { error: 90309999 } })
    const st = memoryState()
    expect(await runOnce(deps(st))).toBe('blocked')
    expect(api.result.mock.calls[0][0].error).toBe('captcha')
  })

  it('capture times out (body null) → result parse_error → done', async () => {
    tabs.openAndCapture.mockResolvedValueOnce({ finalUrl: JOB.url, body: null })
    expect(await runOnce(deps(memoryState()))).toBe('done')
    expect(api.result).toHaveBeenCalledWith({ job_id: JOB.id, ok: false, error: 'parse_error' })
  })

  it('api.result throws network error → retried once with same job_id, then error', async () => {
    api.result.mockRejectedValue(new Error('network'))
    const st = memoryState()
    expect(await runOnce(deps(st))).toBe('error')
    expect(api.result).toHaveBeenCalledTimes(2)
    expect(api.result.mock.calls[1][0].job_id).toBe(JOB.id)
    expect(st.value.lastError).toContain('network')
  })

  it('heartbeat failure → error without claiming', async () => {
    api.heartbeat.mockRejectedValueOnce(new Error('401 Sai token máy đọc'))
    const st = memoryState()
    expect(await runOnce(deps(st))).toBe('error')
    expect(api.claim).not.toHaveBeenCalled()
    expect(st.value.lastError).toContain('401')
  })

  it('pauses itself after 3 captures in a row without get_pc (wiring broken) so products are not marked broken', async () => {
    tabs.openAndCapture.mockResolvedValue({ finalUrl: JOB.url, body: null })
    const st = memoryState()
    let now = 1_000_000
    const d = () => ({ ...deps(st), now: () => (now += 60_000) })
    expect(await runOnce(d())).toBe('done')
    expect(await runOnce(d())).toBe('done')
    expect(await runOnce(d())).toBe('paused')
    expect(st.value.status).toBe('paused')
    expect(st.value.lastError).toContain('3 trang liên tiếp')
    expect(api.result).toHaveBeenCalledTimes(3)
    expect(await runOnce(d())).toBe('paused')
    expect(api.claim).toHaveBeenCalledTimes(3)
  })

  it('a successful capture resets the failure streak; resume() clears it too', async () => {
    const st = memoryState({ captureFailures: 2 })
    expect(await runOnce(deps(st))).toBe('done')
    expect(st.value.captureFailures).toBe(0)
    await st.set({ status: 'paused', captureFailures: 3 })
    await resume(st)
    expect(st.value.captureFailures).toBe(0)
  })
})
