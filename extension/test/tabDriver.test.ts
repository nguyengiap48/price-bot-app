import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

type Listener = (...args: any[]) => void

function fakeChrome() {
  const session: Record<string, unknown> = {}
  const local: Record<string, unknown> = {}
  const msg: Listener[] = []
  const upd: Listener[] = []
  const tabMap = new Map<number, { id: number; url: string }>()
  let nextTab = 7
  const area = (store: Record<string, unknown>) => ({
    get: vi.fn(async (k: string | string[]) => Object.fromEntries((Array.isArray(k) ? k : [k]).filter((x) => x in store).map((x) => [x, store[x]]))),
    set: vi.fn(async (v: Record<string, unknown>) => void Object.assign(store, v)),
  })
  const c = {
    session, local,
    storage: { session: area(session), local: area(local) },
    runtime: { onMessage: { addListener: (f: Listener) => msg.push(f), removeListener: (f: Listener) => msg.splice(msg.indexOf(f), 1) } },
    windows: {
      create: vi.fn(async () => {
        const id = nextTab++
        tabMap.set(id, { id, url: 'about:blank' })
        return { tabs: [{ id }] }
      }),
    },
    tabs: {
      get: vi.fn(async (id: number) => {
        const t = tabMap.get(id)
        if (!t) throw new Error('No tab with id')
        return { ...t }
      }),
      update: vi.fn(async (id: number, p: { url: string }) => {
        tabMap.get(id)!.url = p.url
        return {}
      }),
      onUpdated: { addListener: (f: Listener) => upd.push(f), removeListener: (f: Listener) => upd.splice(upd.indexOf(f), 1) },
    },
    send(tabId: number, body: unknown) {
      for (const f of msg.slice()) f({ source: 'pricebot', kind: 'get_pc', body }, { tab: { id: tabId } })
    },
    navigate(tabId: number, url: string) {
      tabMap.get(tabId)!.url = url
      for (const f of upd.slice()) f(tabId, { url })
    },
    listeners: () => msg.length + upd.length,
    closeTab: (id: number) => tabMap.delete(id),
  }
  return c
}

const pdp = (itemId: string) => ({ error: null, data: { item: { item_id: Number(itemId) } } })
const flush = () => new Promise((r) => setTimeout(r, 0))

let c: ReturnType<typeof fakeChrome>

beforeEach(() => {
  c = fakeChrome()
  vi.stubGlobal('chrome', c)
  vi.resetModules()
})
afterEach(() => vi.unstubAllGlobals())

async function driver() {
  return (await import('../src/tabDriver')).chromeTabs
}

describe('chromeTabs.openAndCapture', () => {
  it('keeps the agent tab id in session storage only (ids are reused after a Chrome restart)', async () => {
    const tabs = await driver()
    const p = tabs.openAndCapture('https://shopee.vn/product/1/2', '2', 1000)
    await flush()
    c.send(7, pdp('2'))
    await p
    expect(c.session.agentTabId).toBe(7)
    expect(c.local.agentTabId).toBeUndefined()
  })

  it('ignores get_pc of another item and from another tab, resolves on the job item', async () => {
    const tabs = await driver()
    const p = tabs.openAndCapture('https://shopee.vn/product/1/2', '2', 1000)
    await flush()
    c.send(7, pdp('999'))
    c.send(8, pdp('2'))
    c.send(7, pdp('2'))
    const r = await p
    expect((r.body as any).data.item.item_id).toBe(2)
    expect(r.finalUrl).toBe('https://shopee.vn/product/1/2')
    expect(c.listeners()).toBe(0)
  })

  it('redirect to a verify page ends the wait with no body', async () => {
    const tabs = await driver()
    const p = tabs.openAndCapture('https://shopee.vn/product/1/2', '2', 1000)
    await flush()
    c.navigate(7, 'https://shopee.vn/verify/traffic')
    const r = await p
    expect(r).toEqual({ finalUrl: 'https://shopee.vn/verify/traffic', body: null })
  })

  it('times out with no body when the page never loads get_pc', async () => {
    const tabs = await driver()
    const r = await tabs.openAndCapture('https://shopee.vn/product/1/2', '2', 20)
    expect(r.body).toBeNull()
    expect(c.listeners()).toBe(0)
  })

  it('reuses the session tab and recreates it when closed', async () => {
    const tabs = await driver()
    const p1 = tabs.openAndCapture('https://shopee.vn/product/1/2', '2', 20)
    await p1
    expect(c.windows.create).toHaveBeenCalledTimes(1)
    await tabs.openAndCapture('https://shopee.vn/product/1/2', '2', 20)
    expect(c.windows.create).toHaveBeenCalledTimes(1)
    c.closeTab(7)
    await tabs.openAndCapture('https://shopee.vn/product/1/2', '2', 20)
    expect(c.windows.create).toHaveBeenCalledTimes(2)
    expect(c.session.agentTabId).toBe(8)
  })
})
