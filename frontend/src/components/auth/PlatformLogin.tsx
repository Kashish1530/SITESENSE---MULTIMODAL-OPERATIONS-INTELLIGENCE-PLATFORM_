import { useState, type FormEvent } from 'react'
import { Eye, EyeOff, HardHat } from 'lucide-react'
import { platformLoginApi } from '../../api/client'
import type { PlatformAdmin } from '../../data/platformAdmin'

type Props = {
  platformName: string
  onLogin: (admin: PlatformAdmin) => void
}

export default function PlatformLogin({ platformName, onLogin }: Props) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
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

  return <main className="flex min-h-screen items-center justify-center bg-gradient-to-br from-[#0c1329] via-[#121a36] to-[#172245] px-4">
    <form onSubmit={submit} className="w-full max-w-md space-y-5 rounded-2xl border border-slate-200/80 bg-white p-8 shadow-2xl">
      <div>
        <div className="mb-3 flex items-center gap-2.5">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-400/15 text-amber-500 ring-1 ring-amber-400/30">
            <HardHat size={21} />
          </div>
          <div>
            <p className="text-sm font-bold tracking-tight text-slate-900">{platformName}</p>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-indigo-600">Platform Administration</p>
          </div>
        </div>
        <h1 className="mt-2 text-2xl font-bold text-slate-900">Platform Super Admin</h1>
        <p className="mt-1.5 text-sm text-slate-600">Sign in with your Super Admin credentials to manage companies, onboarding requests, and platform settings.</p>
      </div>
      <label className="block text-sm font-medium text-slate-700">Email
        <input aria-label="Platform admin email" type="email" autoComplete="username" required value={email} onChange={e => setEmail(e.target.value)} className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15" />
      </label>
      <label className="block text-sm font-medium text-slate-700">Password
        <div className="relative mt-1">
          <input
            aria-label="Platform admin password"
            type={showPassword ? 'text' : 'password'}
            autoComplete="current-password"
            required
            value={password}
            onChange={e => setPassword(e.target.value)}
            className="w-full rounded-xl border border-slate-200 py-2.5 pl-3 pr-11 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
          />
          <button
            type="button"
            aria-label={showPassword ? 'Hide password' : 'Show password'}
            onClick={() => setShowPassword(prev => !prev)}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
          >
            {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
          </button>
        </div>
      </label>
      {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{error}</p>}
      <button type="submit" disabled={isSubmitting} className="w-full rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-3 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60">
        {isSubmitting ? 'Signing in...' : 'Platform Login'}
      </button>
      <p className="text-xs text-slate-500">Sessions are authenticated against the live SiteSense backend and PostgreSQL database.</p>
    </form>
  </main>
}
