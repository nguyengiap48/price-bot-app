import { resume } from '../agentLoop'
import { chromeState } from '../storage'

const LABEL: Record<string, string> = { ok: 'Đang chạy', paused: 'Tạm dừng', captcha: 'Shopee đòi captcha', needs_login: 'Mất đăng nhập Shopee' }
const set = (id: string, text: string) => {
  const el = document.getElementById(id)
  if (el) el.textContent = text
}

async function render(): Promise<void> {
  const st = await chromeState.get()
  set('status', LABEL[st.status] ?? st.status)
  set('pages', st.pagesLeft == null ? '—' : String(st.pagesLeft))
  set('error', st.lastError ?? '—')
}

document.getElementById('pause')?.addEventListener('click', async () => {
  await chromeState.set({ status: 'paused' })
  chrome.runtime.sendMessage({ kind: 'tick-now' }).catch(() => undefined)
  await render()
})
document.getElementById('resume')?.addEventListener('click', async () => {
  await resume(chromeState)
  chrome.runtime.sendMessage({ kind: 'tick-now' }).catch(() => undefined)
  await render()
})

void render()
