const nf = new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 0 })

/** Định dạng VND giống bot: "95.000.000 đ". */
export function formatVnd(n: number): string {
  return `${nf.format(n)} đ`
}

/** Như formatVnd nhưng luôn có dấu: "+20.000.000 đ" / "-1.000 đ". */
export function formatSigned(n: number): string {
  const sign = n >= 0 ? '+' : '-'
  return `${sign}${formatVnd(Math.abs(n))}`
}

/** Rút gọn cho trục biểu đồ: 120.500.000 → "120,5tr". */
export function formatMillions(n: number): string {
  return `${new Intl.NumberFormat('vi-VN', { maximumFractionDigits: 1 }).format(n / 1_000_000)}tr`
}

/** Số có dấu chấm ngăn cách, không kèm "đ": 30000000 → "30.000.000". */
export function formatNumber(n: number): string {
  return nf.format(n)
}

/** Đọc mức giá người dùng nhập ("31.990.000", "31,990,000 đ") → số; không hợp lệ hoặc ≤ 0 → null. */
export function parseVndInput(s: string): number | null {
  const digits = s.replace(/[\s.,đĐ]/g, '')
  if (!/^\d+$/.test(digits)) return null
  const n = Number(digits)
  return Number.isSafeInteger(n) && n > 0 ? n : null
}

/** Khoảng cách từ giá hiện tại tới ngưỡng. */
export function targetGap(current: number | null | undefined, target: number | null | undefined): string | null {
  if (current == null || target == null) return null
  return current <= target ? 'Đã chạm ngưỡng' : `Còn ${formatVnd(current - target)}`
}
