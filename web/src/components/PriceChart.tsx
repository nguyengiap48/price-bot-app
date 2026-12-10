import { CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { formatMillions, formatVnd } from '../lib/format'

export type ChartPoint = { t: string; buy: number; sell: number }
type Props = { points: ChartPoint[] }

const dateFmt = new Intl.DateTimeFormat('vi-VN', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })

export default function PriceChart({ points }: Props) {
  if (points.length === 0) {
    return <p className="py-12 text-center text-sm text-slate-500">Chưa có dữ liệu cho khoảng thời gian này</p>
  }
  const data = points.map((p) => ({ t: new Date(p.t).getTime(), buy: p.buy, sell: p.sell }))
  const showBuy = points.some((p) => p.buy !== p.sell)
  return (
    <ResponsiveContainer width="100%" height={300}>
      <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid stroke="#e2e8f0" strokeDasharray="3 3" />
        <XAxis
          dataKey="t"
          type="number"
          scale="time"
          domain={['dataMin', 'dataMax']}
          tickFormatter={(t: number) => dateFmt.format(t)}
          minTickGap={40}
          fontSize={12}
        />
        <YAxis tickFormatter={formatMillions} width={64} fontSize={12} domain={['auto', 'auto']} />
        <Tooltip
          labelFormatter={(t) => dateFmt.format(Number(t))}
          formatter={(v) => formatVnd(Number(v))}
        />
        {showBuy && <Legend />}
        {showBuy && <Line type="monotone" dataKey="buy" name="Mua" stroke="#0ea5e9" dot={false} strokeWidth={2} />}
        <Line type="monotone" dataKey="sell" name="Bán" stroke="#f59e0b" dot={false} strokeWidth={2} />
      </LineChart>
    </ResponsiveContainer>
  )
}
