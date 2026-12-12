import { Route, Routes } from 'react-router-dom'
import Layout from './components/Layout'
import HomePage from './pages/HomePage'
import LoginPage from './pages/LoginPage'
import MarketPage from './pages/MarketPage'
import ProductPage from './pages/ProductPage'
import WatchesPage from './pages/WatchesPage'

function NotFound() {
  return <p className="text-slate-600">Không tìm thấy trang.</p>
}

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<HomePage />} />
        <Route path="p/:id" element={<ProductPage />} />
        <Route path="market" element={<MarketPage />} />
        <Route path="login" element={<LoginPage />} />
        <Route path="me/watches" element={<WatchesPage />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  )
}
