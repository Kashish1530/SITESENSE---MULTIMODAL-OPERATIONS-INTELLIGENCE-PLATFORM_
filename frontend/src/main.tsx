import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import AccountSetup from './components/auth/AccountSetup.tsx'

const normalizedPath = window.location.pathname.replace(/\/+$/, '')
const isAccountSetupRoute = normalizedPath === '/auth/setup'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {isAccountSetupRoute ? <AccountSetup /> : <App />}
  </StrictMode>,
)
