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
