import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { ConsolePage } from './pages/consola/ConsolePage'
import { PortalPage } from './pages/portal/PortalPage'
import { TechnicianPage } from './pages/tecnico/TechnicianPage'

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/consola" element={<ConsolePage />} />
        <Route path="/portal/*" element={<PortalPage />} />
        <Route path="/tecnico" element={<TechnicianPage />} />
        <Route path="*" element={<Navigate to="/consola" replace />} />
      </Routes>
    </BrowserRouter>
  )
}

export default App
