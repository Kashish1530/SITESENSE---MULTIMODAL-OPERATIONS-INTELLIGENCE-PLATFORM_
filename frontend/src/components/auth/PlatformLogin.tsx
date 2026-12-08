import { useState, type FormEvent } from 'react'
import {
  authenticatePlatformAdmin,
  PLATFORM_ADMIN,
  PLATFORM_DEMO_PASSWORD,
  type PlatformAdminAccount,
} from '../../data/platformAdmin'

type Props = {
  platformName: string
  administrators: PlatformAdminAccount[]
  onLogin: (email: string, password: string) => void
}

export default function PlatformLogin({ platformName, administrators, onLogin }: Props) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    const admin = authenticatePlatformAdmin(email, password, administrators)
    if (admin) onLogin(email, password)
    else setError('Invalid platform admin email or password.')
  }

  return <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4">
    <form onSubmit={submit} className="w-full max-w-md space-y-5 rounded-2xl bg-white p-8 shadow-xl">
      <div>
        <p className="text-sm font-semibold text-blue-600">{platformName}</p>
        <h1 className="mt-2 text-2xl font-bold text-slate-900">Platform Super Admin</h1>
        <p className="mt-2 text-sm text-slate-600">Frontend demo authentication only. Administrator records and credentials are held in memory and reset on reload. Not for production use.</p>
      </div>
      <label className="block text-sm font-medium text-slate-700">Email
        <input aria-label="Platform admin email" type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2" />
      </label>
      <label className="block text-sm font-medium text-slate-700">Password
        <input aria-label="Platform admin password" type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2" />
      </label>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      <button type="submit" className="w-full rounded-lg bg-blue-600 px-4 py-3 font-semibold text-white">Platform Login</button>
      <p className="text-xs text-slate-500">Demo credentials: {PLATFORM_ADMIN.email} / {PLATFORM_DEMO_PASSWORD}</p>
      <p className="text-xs text-slate-500">New demo administrators can sign in during this app session. Their account and session may not survive a reload.</p>
    </form>
  </main>
}
