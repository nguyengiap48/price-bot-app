import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import PriceLabelBadge from './PriceLabelBadge'

describe('PriceLabelBadge', () => {
  it.each([
    ['good', 'Giá tốt'],
    ['fake_sale', 'Nghi sale ảo'],
    ['normal', 'Bình thường'],
    ['insufficient_data', 'Chưa đủ dữ liệu'],
  ] as const)('%s → %s', (label, text) => {
    render(<PriceLabelBadge label={label} />)
    expect(screen.getByText(text)).toBeInTheDocument()
  })
})
