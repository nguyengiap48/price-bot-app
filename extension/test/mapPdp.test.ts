import { describe, expect, it } from 'vitest'
import { SHOPEE_UNIT, mapPdp } from '../src/shopee/mapPdp'
import voucherFx from './fixtures/get_pc_voucher.json'
import rangeFx from './fixtures/get_pc_range.json'

const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x))

describe('mapPdp', () => {
  it('maps voucher fixture', () => {
    const r = mapPdp(voucherFx, '52157713787')
    expect(r.ok).toBe(true)
    if (!r.ok) return
    expect(r.data.price).toBe(139000)
    expect(r.data.pre_voucher_price).toBe(144000)
    expect(r.data.list_price).toBe(200000)
    expect(r.data.title).toBe(voucherFx.data.item.title)
    expect(r.data.in_stock).toBe(true)
    expect(r.data.image_url).toBe('https://down-vn.img.susercontent.com/file/vn-11134207-81ztc-mm9pfdlk4ttw40')
    expect(r.data.voucher_info).toEqual({ shop_voucher: { code: 'NV9S3432', discount: 5000 }, platform_voucher: null })
  })

  it('maps range price', () => {
    const r = mapPdp(rangeFx, '45259369930')
    expect(r.ok && r.data.price).toBe(rangeFx.data.product_price.price.range_min / SHOPEE_UNIT)
    expect(r.ok && r.data.price).toBeGreaterThan(0)
    expect(r.ok && r.data.voucher_info).toBeNull()
  })

  it('falls back to item price when no final price', () => {
    const fx = clone(voucherFx) as Record<string, any>
    delete fx.data.product_price
    const r = mapPdp(fx, '52157713787')
    expect(r.ok && r.data.price).toBe(144000)
    expect(r.ok && r.data.pre_voucher_price).toBe(144000)
    expect(r.ok && r.data.voucher_info).toBeNull()
  })

  it('ignores get_pc of a different item', () => {
    expect(mapPdp(voucherFx, '999')).toEqual({ ok: false, reason: 'other_item' })
  })

  it('body with error 90309999 is blocked', () => {
    expect(mapPdp({ error: 90309999, is_login: false }, '1')).toEqual({ ok: false, reason: 'blocked' })
  })

  it('missing item is a parse error', () => {
    expect(mapPdp({ error: null, data: {} }, '1')).toEqual({ ok: false, reason: 'parse_error' })
    expect(mapPdp(null, '1')).toEqual({ ok: false, reason: 'parse_error' })
  })

  it('in_stock follows is_unavailable and models[].has_stock', () => {
    const gone = clone(voucherFx) as Record<string, any>
    gone.data.item.is_unavailable = true
    expect(mapPdp(gone, '52157713787').ok && (mapPdp(gone, '52157713787') as any).data.in_stock).toBe(false)
    const noStock = clone(voucherFx) as Record<string, any>
    for (const m of noStock.data.item.models) m.has_stock = false
    expect((mapPdp(noStock, '52157713787') as any).data.in_stock).toBe(false)
    const noModels = clone(voucherFx) as Record<string, any>
    noModels.data.item.models = []
    noModels.data.item.stock_display = 'HẾT HÀNG'
    expect((mapPdp(noModels, '52157713787') as any).data.in_stock).toBe(false)
  })

  it('rejects non-positive price', () => {
    const fx = clone(voucherFx) as Record<string, any>
    fx.data.product_price.price.single_value = 0
    fx.data.item.price = 0
    fx.data.item.price_min = 0
    expect(mapPdp(fx, '52157713787')).toEqual({ ok: false, reason: 'parse_error' })
  })
})
