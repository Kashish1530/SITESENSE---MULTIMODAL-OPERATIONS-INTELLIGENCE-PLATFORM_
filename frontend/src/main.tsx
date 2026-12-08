import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import AccountSetup from './components/auth/AccountSetup.tsx'

// The invitation email links to /auth/setup?token=<single-use token>. This
// route renders before the main app so an unauthenticated invitee can consume
// the token without a session. The token is read from the URL, sent only to
// the acceptance endpoint, and never stored in browser storage.
const normalizedPath = window.location.pathname.replace(/\/+$/, '')
const isAccountSetupRoute = normalizedPath === '/auth/setup'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {isAccountSetupRoute ? <AccountSetup /> : <App />}
  </StrictMode>,
)
