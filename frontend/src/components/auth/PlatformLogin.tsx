import { useState, type FormEvent } from 'react'
import { Activity, ArrowLeft, CheckCircle2, Eye, EyeOff } from 'lucide-react'
import { platformForgotPasswordApi } from '../../api/client'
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
  onForgotPassword?: (email: string) => Promise<{ message?: string } | void>
}

export default function PlatformLogin({ administrators, isSynced = false, onLogin, onForgotPassword }: Props) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [forgotMode, setForgotMode] = useState(false)
  const [resetEmail, setResetEmail] = useState('')
  const [resetSubmitting, setResetSubmitting] = useState(false)
  const [resetError, setResetError] = useState('')
  const [resetNotice, setResetNotice] = useState('')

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

  function openForgotMode() {
    setResetEmail(email)
    setResetError('')
    setResetNotice('')
    setForgotMode(true)
  }

  function closeForgotMode() {
    setResetError('')
    setResetNotice('')
    setForgotMode(false)
  }

  async function submitForgot(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const trimmed = resetEmail.trim()
    if (!trimmed) {
      setResetError('Please enter your Super Admin email address.')
      return
    }
    if (!isSynced && !onForgotPassword) {
      setResetError('Password reset emails require the live SiteSense backend connection.')
      return
    }
    setResetSubmitting(true)
    setResetError('')
    setResetNotice('')
    try {
      const res = onForgotPassword
        ? await onForgotPassword(trimmed)
        : await platformForgotPasswordApi(trimmed)
      setResetNotice(
        res?.message ||
          'If an account matches those details, password reset instructions have been sent.',
      )
    } catch (err: any) {
      setResetError(err?.message || 'Unable to process password reset request right now.')
    } finally {
      setResetSubmitting(false)
    }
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

        {forgotMode ? (
          <form onSubmit={submitForgot} className="flex flex-col justify-center px-6 py-10 sm:px-12 lg:px-14">
            <div className="mx-auto w-full max-w-md space-y-5">
              <div className="flex items-center gap-3 lg:hidden">
                <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white">
                  <Activity size={25} />
                </div>
                <div>
                  <p className="text-xl font-bold tracking-tight text-slate-900">SiteSense</p>
                  <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
                    Operations Intelligence
                  </p>
                </div>
              </div>
              <div>
                <h1 className="text-2xl font-bold text-slate-900">Reset Super Admin password</h1>
                <p className="mt-1.5 text-sm text-slate-600">
                  Enter your registered Super Admin email address and we will send a single-use reset link.
                </p>
              </div>
              <label className="block text-sm font-medium text-slate-700">
                Email
                <input
                  aria-label="Reset platform admin email"
                  type="email"
                  autoComplete="username"
                  required
                  value={resetEmail}
                  onChange={e => setResetEmail(e.target.value)}
                  placeholder="Enter your platform admin email"
                  className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
                />
              </label>
              {resetError && <p role="alert" className="text-sm font-medium text-red-700">{resetError}</p>}
              {resetNotice && (
                <div role="status" className="flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
                  <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-emerald-600" />
                  <span>{resetNotice}</span>
                </div>
              )}
              <button
                type="submit"
                disabled={resetSubmitting}
                className="w-full rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-3 font-semibold text-white shadow-sm hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60"
              >
                {resetSubmitting ? 'Sending reset link...' : 'Send reset link'}
              </button>
              <button
                type="button"
                onClick={closeForgotMode}
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
              >
                <ArrowLeft size={16} />
                Back to sign in
              </button>
            </div>
          </form>
        ) : (
        <form onSubmit={submit} className="flex flex-col justify-center px-6 py-10 sm:px-12 lg:px-14">
          <div className="mx-auto w-full max-w-md space-y-5">
        <div className="flex items-center gap-3 lg:hidden">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-blue-600 text-white">
            <Activity size={25} />
          </div>
          <div>
            <p className="text-xl font-bold tracking-tight text-slate-900">SiteSense</p>
            <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-500">
              Operations Intelligence
            </p>
          </div>
        </div>
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Platform Super Admin</h1>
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
        <div>
          <label htmlFor="platform-admin-password" className="block text-sm font-medium text-slate-700">
            Password
          </label>
          <div className="relative mt-1">
            <input
              id="platform-admin-password"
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
        </div>
        {error && <p role="alert" className="text-sm font-medium text-red-700">{error}</p>}
        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-3 font-semibold text-white shadow-sm hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60"
        >
          {submitting ? 'Signing in...' : 'Platform Login'}
        </button>
        <div className="text-center">
          <button
            type="button"
            onClick={openForgotMode}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-sm font-semibold text-indigo-700 transition hover:bg-indigo-100"
          >
            Forgot password?
          </button>
        </div>
        {!isSynced && (
          <p className="text-xs text-slate-500">
            New demo administrators can sign in during this app session. Their account and session may not survive a reload.
          </p>
        )}
          </div>
        </form>
        )}
      </div>
    </main>
  )
}
