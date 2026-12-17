const $ = (id: string) => document.getElementById(id) as HTMLInputElement

async function load(): Promise<void> {
  const s = await chrome.storage.local.get(['apiBase', 'token'])
  $('apiBase').value = String(s.apiBase ?? '')
  $('token').value = String(s.token ?? '')
}

document.getElementById('save')?.addEventListener('click', async () => {
  const msg = document.getElementById('msg') as HTMLElement
  let origin: string
  try {
    origin = new URL($('apiBase').value.trim()).origin
  } catch {
    msg.textContent = 'URL không hợp lệ'
    return
  }
  // Chỉ xin quyền gọi đúng máy chủ Price Bot
  const granted = await chrome.permissions.request({ origins: [`${origin}/*`] })
  if (!granted) {
    msg.textContent = 'Chưa được cấp quyền truy cập máy chủ này'
    return
  }
  await chrome.storage.local.set({ apiBase: origin, token: $('token').value.trim() })
  msg.textContent = 'Đã lưu'
  chrome.runtime.sendMessage({ kind: 'tick-now' }).catch(() => undefined)
})

void load()
