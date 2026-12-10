import { useState, type FormEvent } from 'react'
import { Activity, Eye, EyeOff, HardHat, ShieldCheck } from 'lucide-react'
import ThreeBackground from './ThreeBackground'
import {
  authenticatePlatformAdmin,
  type PlatformAdminAccount,
} from '../../data/platformAdmin'

type Props = {
  platformName: string
  administrators: PlatformAdminAccount[]
  isSynced?: boolean
  onLogin: (email: string, password: string) => void | Promise<boolean | string | void>
}

export default function PlatformLogin({ platformName, administrators, isSynced = false, onLogin }: Props) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    if (isSynced) {
      setSubmitting(true)
      try {
        const result = await onLogin(email, password)
        if (result === false) {
          setError('Invalid platform admin email or password.')
        } else if (typeof result === 'string' && result) {
          setError(result)
        }
      } catch (err: any) {
        setError(err?.message || 'Invalid platform admin email or password.')
      } finally {
        setSubmitting(false)
      }
      return
    }
    const admin = authenticatePlatformAdmin(email, password, administrators)
    if (admin) onLogin(email, password)
    else setError('Invalid platform admin email or password.')
  }

  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-slate-950 px-4 py-10">
      {/* Interactive 3D Objects Roaming Canvas (same background as company login) */}
      <ThreeBackground />

      <div className="relative z-10 grid w-full max-w-5xl overflow-hidden rounded-3xl border border-white/10 bg-white/95 shadow-2xl backdrop-blur-xl lg:grid-cols-2">
        {/* Brand panel (same as company login) */}
        <section className="relative hidden flex-col justify-between overflow-hidden bg-slate-950 p-10 text-white lg:flex">
          <div className="absolute -right-24 -top-24 h-80 w-80 rounded-full bg-blue-600/20 blur-3xl" />
          <div className="absolute -bottom-24 -left-24 h-80 w-80 rounded-full bg-cyan-500/10 blur-3xl" />

          <div className="relative flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-blue-600">
              <Activity size={25} />
            </div>
            <div>
              <h1 className="text-xl font-bold tracking-tight">SiteSense</h1>
              <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">
                Operations Intelligence
              </p>
            </div>
          </div>

          <div className="relative my-12">
            <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-blue-400/20 bg-blue-400/10 px-3 py-1.5 text-xs font-medium text-blue-200">
              <ShieldCheck size={14} />
              Intelligent operations platform
            </div>

            <h2 className="max-w-md text-4xl font-semibold leading-tight tracking-tight">
              See more.
              <br />
              Understand better.
              <br />
              <span className="text-blue-400">Act smarter.</span>
            </h2>

            <p className="mt-5 max-w-sm text-sm leading-7 text-slate-400">
              Bring inspections, evidence, operational insights
              and team workflows together in one workspace.
            </p>
          </div>

          <div className="relative border-t border-white/10 pt-5">
            <p className="text-xs text-slate-500">
              SiteSense · Multimodal Operations Intelligence
            </p>
          </div>
        </section>

        <form onSubmit={submit} className="flex flex-col justify-center px-6 py-10 sm:px-12 lg:px-14">
          <div className="mx-auto w-full max-w-md space-y-5">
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
          <p className="mt-1.5 text-sm text-slate-600">
            {isSynced
              ? 'Sign in to manage the platform.'
              : 'Frontend demo authentication only. Administrator records and credentials are held in memory and reset on reload. Not for production use.'}
          </p>
        </div>
        <label className="block text-sm font-medium text-slate-700">
          Email
          <input
            aria-label="Platform admin email"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={e => setEmail(e.target.value)}
            className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
          />
        </label>
        <label className="block text-sm font-medium text-slate-700">
          Password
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
              className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-700"
            >
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
        </label>
        {error && <p role="alert" className="text-sm font-medium text-red-700">{error}</p>}
        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-3 font-semibold text-white shadow-sm hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60"
        >
          {submitting ? 'Signing in...' : 'Platform Login'}
        </button>
        <p className="text-xs text-slate-500">Sessions are authenticated against the live SiteSense backend and PostgreSQL database.</p>
        {!isSynced && (
          <p className="text-xs text-slate-500">
            New demo administrators can sign in during this app session. Their account and session may not survive a reload.
          </p>
        )}
          </div>
        </form>
      </div>
    </main>
  )
}
