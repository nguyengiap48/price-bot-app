import { describe, expect, it } from 'vitest'
import { detectBlock } from '../src/shopee/detectBlock'

describe('detectBlock', () => {
  it('verify page is captcha', () => {
    expect(detectBlock('https://shopee.vn/verify/traffic?is_initial=true')).toBe('captcha')
    expect(detectBlock('https://shopee.vn/verify/captcha?x=1')).toBe('captcha')
  })
  it('login page is needs_login', () => {
    expect(detectBlock('https://shopee.vn/buyer/login?next=https%3A%2F%2Fshopee.vn%2Fproduct%2F1%2F2')).toBe('needs_login')
  })
  it('product page is fine', () => {
    expect(detectBlock('https://shopee.vn/product/1541796848/52157713787')).toBeNull()
    expect(detectBlock('https://shopee.vn/Tai-nghe-i.1.2')).toBeNull()
  })
})
