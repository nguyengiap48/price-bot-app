/** Trang Shopee chuyển sang captcha hoặc đăng nhập: máy đọc phải dừng và chờ người xử lý. */
export function detectBlock(url: string): 'captcha' | 'needs_login' | null {
  let path: string
  try {
    path = new URL(url).pathname
  } catch {
    return null
  }
  if (path.startsWith('/verify/')) return 'captcha'
  if (path.startsWith('/buyer/login')) return 'needs_login'
  return null
}
