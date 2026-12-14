import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import AccountSetup from './components/auth/AccountSetup.tsx'
import ResetPassword from './components/auth/ResetPassword.tsx'

const normalizedPath = window.location.pathname.replace(/\/+$/, '')
const isAccountSetupRoute = normalizedPath === '/auth/setup'
const isResetPasswordRoute = normalizedPath === '/auth/reset-password'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {isAccountSetupRoute ? <AccountSetup /> : isResetPasswordRoute ? <ResetPassword /> : <App />}
  </StrictMode>,
)
