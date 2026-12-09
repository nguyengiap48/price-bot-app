import { Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import MarketPage from './pages/MarketPage'

function NotFound() {
  return <p className="text-slate-600">Không tìm thấy trang.</p>
}

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to="/market" replace />} />
        <Route path="market" element={<MarketPage />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}
