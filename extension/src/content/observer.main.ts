/**
 * Chạy trong trang shopee.vn (MAIN world). CHỈ ĐỌC: clone response get_pc mà trang tự tải và chuyển cho relay.
 * Không đổi URL, header hay body của bất kỳ request nào; response trả cho trang giữ nguyên.
 */
const MARK = '/api/v4/pdp/get_pc'
const post = (body: unknown) => window.postMessage({ source: 'pricebot', kind: 'get_pc', body }, location.origin)

const originalFetch = window.fetch
window.fetch = async function (this: unknown, ...args: Parameters<typeof fetch>) {
  const response = await originalFetch.apply(this, args)
  try {
    const input = args[0]
    const url = typeof input === 'string' ? input : input instanceof Request ? input.url : String(input)
    if (url.includes(MARK)) response.clone().json().then(post, () => undefined)
  } catch {
    // quan sát lỗi thì bỏ qua, không ảnh hưởng trang
  }
  return response
}

const originalOpen = XMLHttpRequest.prototype.open
XMLHttpRequest.prototype.open = function (this: XMLHttpRequest, method: string, url: string | URL, ...rest: unknown[]) {
  if (String(url).includes(MARK)) {
    this.addEventListener('load', () => {
      try {
        if (this.responseType === 'json') post(this.response)
        else if (this.responseType === '' || this.responseType === 'text') post(JSON.parse(this.responseText))
      } catch {
        // bỏ qua
      }
    })
  }
  return (originalOpen as (...a: unknown[]) => void).call(this, method, url, ...rest)
} as typeof XMLHttpRequest.prototype.open
