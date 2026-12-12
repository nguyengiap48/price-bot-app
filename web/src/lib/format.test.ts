import { describe, expect, it } from 'vitest'
import { formatSigned, formatVnd, parseVndInput, targetGap } from './format'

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

describe('parseVndInput', () => {
  it('nhận số có dấu chấm/phẩy/đ', () => {
    expect(parseVndInput('31.990.000')).toBe(31990000)
    expect(parseVndInput(' 31,990,000 đ ')).toBe(31990000)
    expect(parseVndInput('0')).toBeNull()
    expect(parseVndInput('abc')).toBeNull()
    expect(parseVndInput('')).toBeNull()
  })
})

describe('targetGap', () => {
  it('khoảng cách tới ngưỡng', () => {
    expect(targetGap(32_000_000, 30_000_000)).toBe('Còn 2.000.000 đ')
    expect(targetGap(29_000_000, 30_000_000)).toBe('Đã chạm ngưỡng')
    expect(targetGap(null, 1)).toBeNull()
    expect(targetGap(1, null)).toBeNull()
  })
})
