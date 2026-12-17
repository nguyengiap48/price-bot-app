export const SHOP_NAMES: Record<string, string> = {
  tiki: 'Tiki',
  cellphones: 'CellphoneS',
  fptshop: 'FPT Shop',
  tgdd: 'Thế Giới Di Động',
  shopee: 'Shopee',
}

export function shopName(code: string): string {
  return SHOP_NAMES[code] ?? code
}
