import { describe, expect, it } from 'vitest'
import { MAX_PENDING_POLLS, nextPollDelay } from './poll'

describe('nextPollDelay', () => {
  it('chỉ polling khi đang pending và chưa hết lượt', () => {
    expect(nextPollDelay('pending', 0)).toBe(3000)
    expect(nextPollDelay('pending', MAX_PENDING_POLLS)).toBe(false)
    expect(nextPollDelay('active', 0)).toBe(false)
    expect(nextPollDelay(undefined, 0)).toBe(false)
  })
})
