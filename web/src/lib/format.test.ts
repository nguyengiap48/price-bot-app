import { describe, expect, it } from 'vitest'
import { formatSigned, formatVnd } from './format'

describe('formatVnd', () => {
  it('định dạng giống fmt_vnd của bot', () => {
    expect(formatVnd(95000000)).toBe('95.000.000 đ')
    expect(formatVnd(0)).toBe('0 đ')
  })
})

describe('formatSigned', () => {
  it('luôn có dấu', () => {
    expect(formatSigned(20000000)).toBe('+20.000.000 đ')
    expect(formatSigned(-1000)).toBe('-1.000 đ')
  })
})
