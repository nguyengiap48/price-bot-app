import { render } from '@testing-library/react'
import { cloneElement, type ReactElement } from 'react'
import { describe, expect, it, vi } from 'vitest'
import PriceChart from './PriceChart'

vi.mock('recharts', async (importOriginal) => {
  const mod = await importOriginal<typeof import('recharts')>()
  return {
    ...mod,
    // jsdom không đo kích thước: đưa thẳng width/height cho chart
    ResponsiveContainer: ({ children }: { children: ReactElement<{ width?: number; height?: number }> }) =>
      cloneElement(children, { width: 800, height: 300 }),
  }
})

describe('PriceChart', () => {
  // Recharts 3 tự vẽ chấm cho dữ liệu 1 điểm (shouldRenderDots) dù dot={false}; test giữ hành vi này khi nâng cấp
  it('vẽ chấm khi chỉ có một điểm (sản phẩm mới thêm)', () => {
    const { container } = render(<PriceChart points={[{ t: '2026-12-10T00:00:00Z', buy: 100, sell: 100 }]} />)
    expect(container.querySelectorAll('.recharts-dot').length).toBeGreaterThan(0)
  })
})
