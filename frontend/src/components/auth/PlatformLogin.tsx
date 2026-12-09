import { useState, type FormEvent } from 'react'
import { platformLoginApi } from '../../api/client'
import type { PlatformAdmin } from '../../data/platformAdmin'

type Props = {
  platformName: string
  onLogin: (admin: PlatformAdmin) => void
}

export default function PlatformLogin({ platformName, onLogin }: Props) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setIsSubmitting(true)
    try {
      const { admin } = await platformLoginApi(email, password)
      onLogin(admin)
    } catch (err: any) {
      setError(err?.message || 'Invalid platform admin email or password.')
    } finally {
      setIsSubmitting(false)
    }
  }

  return <main className="flex min-h-screen items-center justify-center bg-slate-950 px-4">
    <form onSubmit={submit} className="w-full max-w-md space-y-5 rounded-2xl bg-white p-8 shadow-xl">
      <div>
        <p className="text-sm font-semibold text-blue-600">{platformName}</p>
        <h1 className="mt-2 text-2xl font-bold text-slate-900">Platform Super Admin</h1>
        <p className="mt-2 text-sm text-slate-600">Sign in with your Super Admin credentials to manage companies, onboarding requests, and platform settings.</p>
      </div>
      <label className="block text-sm font-medium text-slate-700">Email
        <input aria-label="Platform admin email" type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2" />
      </label>
      <label className="block text-sm font-medium text-slate-700">Password
        <input aria-label="Platform admin password" type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2" />
      </label>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      <button type="submit" disabled={isSubmitting} className="w-full rounded-lg bg-blue-600 px-4 py-3 font-semibold text-white disabled:opacity-60">
        {isSubmitting ? 'Signing in...' : 'Platform Login'}
      </button>
      <p className="text-xs text-slate-500">Sessions are authenticated against the live SiteSense backend and PostgreSQL database.</p>
    </form>
  </main>
}
