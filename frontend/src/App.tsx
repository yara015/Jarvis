import { Routes, Route, Navigate } from 'react-router-dom'
import SignIn from './pages/SignIn'
import Register from './pages/Register'
import Home from './pages/Home'
import { getStoredToken } from './api/client'

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const token = getStoredToken()
  if (!token) return <Navigate to="/signin" replace />
  return <>{children}</>
}

export default function App() {
  return (
    <Routes>
      <Route path="/signin" element={<SignIn />} />
      <Route path="/register" element={<Register />} />
      <Route path="/" element={<ProtectedRoute><Home /></ProtectedRoute>} />
      <Route path="*" element={<Navigate to="/signin" replace />} />
    </Routes>
  )
}
