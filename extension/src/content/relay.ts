/** ISOLATED world: chuyển dữ liệu observer gửi lên service worker (chỉ message của chính trang này). */
window.addEventListener('message', (event) => {
  if (event.source !== window || event.origin !== location.origin) return
  const data = event.data as { source?: string; kind?: string } | null
  if (data?.source === 'pricebot' && data.kind === 'get_pc') chrome.runtime.sendMessage(data).catch(() => undefined)
})
