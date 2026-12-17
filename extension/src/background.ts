import { runOnce } from './agentLoop'
import { httpApi } from './api'
import { chromeState, getSettings } from './storage'
import { chromeTabs } from './tabDriver'

let running = false

async function tick(): Promise<void> {
  if (running) return
  running = true
  try {
    const api = httpApi(await getSettings())
    await runOnce({ api, tabs: chromeTabs, state: chromeState, now: () => Date.now(), version: chrome.runtime.getManifest().version })
  } finally {
    running = false
  }
}

chrome.runtime.onInstalled.addListener(() => chrome.alarms.create('tick', { periodInMinutes: 1 }))
chrome.runtime.onStartup.addListener(() => chrome.alarms.create('tick', { periodInMinutes: 1 }))
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === 'tick') void tick()
})
chrome.runtime.onMessage.addListener((msg: { kind?: string }, sender) => {
  if (msg?.kind === 'tick-now' && !sender.tab) void tick()
})
