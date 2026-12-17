/** Một nhịp của máy đọc: heartbeat → (nếu được) xin 1 việc → mở trang → nộp kết quả. Thuần, test được. */
import { detectBlock } from './shopee/detectBlock'
import { type AgentProductData, mapPdp } from './shopee/mapPdp'

export type AgentStatus = 'ok' | 'paused' | 'captcha' | 'needs_login'
export type AgentState = {
  status: AgentStatus
  lastError: string | null
  lastClaimAt: number | null
  pagesLeft: number | null
  /** Số trang liên tiếp không bắt được get_pc (không phải do bị chặn). */
  captureFailures: number
}
export type AgentConfig = { min_page_gap_seconds: number; pages_left_today: number }
export type AgentJob = { id: string; kind: 'product'; url: string; product_id: number; item_id: string }
export type AgentError = 'not_found' | 'parse_error' | 'needs_login' | 'captcha'
export type AgentResultBody =
  | { job_id: string; ok: true; data: AgentProductData }
  | { job_id: string; ok: false; error: AgentError }

export interface AgentApi {
  heartbeat(body: { version: string; status: AgentStatus; detail: string | null }): Promise<AgentConfig>
  claim(): Promise<AgentJob | null>
  result(body: AgentResultBody): Promise<void>
}
export interface TabDriver {
  openAndCapture(url: string, itemId: string, timeoutMs: number): Promise<{ finalUrl: string; body: unknown | null }>
}
export interface StateStore {
  get(): Promise<AgentState>
  set(patch: Partial<AgentState>): Promise<void>
}
export type LoopDeps = { api: AgentApi; tabs: TabDriver; state: StateStore; now(): number; version: string }
export type LoopOutcome = 'paused' | 'idle' | 'done' | 'blocked' | 'error'

export const CAPTURE_TIMEOUT_MS = 30_000
/** Quá ngần này trang liên tiếp không đọc được: nhiều khả năng extension hỏng, tự dừng thay vì làm hỏng sản phẩm. */
export const MAX_CAPTURE_FAILURES = 3

const message = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** Admin đã tự giải captcha / đăng nhập lại trên Chrome này. */
export async function resume(state: StateStore): Promise<void> {
  await state.set({ status: 'ok', lastError: null, captureFailures: 0 })
}

async function submit(deps: LoopDeps, body: AgentResultBody): Promise<boolean> {
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      await deps.api.result(body)
      return true
    } catch (e) {
      if (attempt === 1) await deps.state.set({ lastError: `Nộp kết quả lỗi: ${message(e)}` })
    }
  }
  return false
}

export async function runOnce(deps: LoopDeps): Promise<LoopOutcome> {
  const st = await deps.state.get()
  let config: AgentConfig
  try {
    config = await deps.api.heartbeat({ version: deps.version, status: st.status, detail: st.lastError })
  } catch (e) {
    await deps.state.set({ lastError: `Heartbeat lỗi: ${message(e)}` })
    return 'error'
  }
  await deps.state.set({ pagesLeft: config.pages_left_today })
  if (st.status === 'paused') return 'paused'
  if (st.status === 'captcha' || st.status === 'needs_login') return 'blocked'
  if (config.pages_left_today <= 0) return 'idle'
  if (st.lastClaimAt != null && deps.now() - st.lastClaimAt < config.min_page_gap_seconds * 1000) return 'idle'

  let job: AgentJob | null
  try {
    job = await deps.api.claim()
  } catch (e) {
    await deps.state.set({ lastError: `Xin việc lỗi: ${message(e)}` })
    return 'error'
  }
  if (job == null) return 'idle'
  await deps.state.set({ lastClaimAt: deps.now() })

  const capture = await deps.tabs.openAndCapture(job.url, job.item_id, CAPTURE_TIMEOUT_MS)
  let block = detectBlock(capture.finalUrl)
  let body: AgentResultBody
  if (block) {
    body = { job_id: job.id, ok: false, error: block }
  } else if (capture.body == null) {
    body = { job_id: job.id, ok: false, error: 'parse_error' }
  } else {
    const mapped = mapPdp(capture.body, job.item_id)
    if (mapped.ok) body = { job_id: job.id, ok: true, data: mapped.data }
    else if (mapped.reason === 'blocked') {
      block = 'captcha'
      body = { job_id: job.id, ok: false, error: 'captcha' }
    } else body = { job_id: job.id, ok: false, error: 'parse_error' }
  }
  if (block) await deps.state.set({ status: block, lastError: block === 'captcha' ? 'Shopee đòi captcha' : 'Mất đăng nhập Shopee' })
  const captureFailed = !block && capture.body == null
  const failures = captureFailed ? st.captureFailures + 1 : 0
  const pause = failures >= MAX_CAPTURE_FAILURES
  await deps.state.set(
    pause
      ? { captureFailures: failures, status: 'paused', lastError: `${failures} trang liên tiếp không đọc được dữ liệu — kiểm tra extension rồi bấm Tiếp tục` }
      : { captureFailures: failures },
  )
  if (!(await submit(deps, body))) return 'error'
  if (block) return 'blocked'
  if (pause) return 'paused'
  if (!captureFailed) await deps.state.set({ lastError: null })
  return 'done'
}
