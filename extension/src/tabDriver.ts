import type { TabDriver } from './agentLoop'
import { detectBlock } from './shopee/detectBlock'

/** Một tab cố định trong cửa sổ riêng; mỗi việc điều hướng tab đó và chờ get_pc của đúng sản phẩm.
 * Id tab lưu ở storage.session: Chrome đánh lại id sau mỗi lần khởi động, lưu lâu dài sẽ chiếm nhầm tab khác. */
async function agentTab(): Promise<number> {
  const { agentTabId } = await chrome.storage.session.get('agentTabId')
  if (typeof agentTabId === 'number') {
    try {
      await chrome.tabs.get(agentTabId)
      return agentTabId
    } catch {
      // tab đã bị đóng: tạo lại
    }
  }
  const win = await chrome.windows.create({ url: 'about:blank', focused: false })
  const id = win?.tabs?.[0]?.id
  if (id == null) throw new Error('Không tạo được tab máy đọc')
  await chrome.storage.session.set({ agentTabId: id })
  return id
}

type PdpMessage = { source: 'pricebot'; kind: 'get_pc'; body: { data?: { item?: { item_id?: unknown } } } }

export const chromeTabs: TabDriver = {
  async openAndCapture(url, itemId, timeoutMs) {
    const tabId = await agentTab()
    const body = await new Promise<unknown | null>((resolve) => {
      const done = (value: unknown | null) => {
        clearTimeout(timer)
        chrome.runtime.onMessage.removeListener(onMessage)
        chrome.tabs.onUpdated.removeListener(onUpdated)
        resolve(value)
      }
      const onMessage = (msg: PdpMessage, sender: chrome.runtime.MessageSender) => {
        if (sender.tab?.id !== tabId || msg?.source !== 'pricebot' || msg.kind !== 'get_pc') return
        if (String(msg.body?.data?.item?.item_id) === itemId || (msg.body as { error?: unknown })?.error != null) done(msg.body)
      }
      const onUpdated = (id: number, info: chrome.tabs.OnUpdatedInfo) => {
        if (id === tabId && info.url && detectBlock(info.url)) done(null)
      }
      const timer = setTimeout(() => done(null), timeoutMs)
      chrome.runtime.onMessage.addListener(onMessage)
      chrome.tabs.onUpdated.addListener(onUpdated)
      chrome.tabs.update(tabId, { url }).catch(() => done(null))
    })
    const tab = await chrome.tabs.get(tabId)
    return { finalUrl: tab.url ?? tab.pendingUrl ?? url, body }
  },
}
