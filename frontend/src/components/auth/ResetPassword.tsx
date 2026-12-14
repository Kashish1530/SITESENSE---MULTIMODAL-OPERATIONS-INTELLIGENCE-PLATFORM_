import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react'
import {
  ApiException,
  confirmResetPasswordApi,
  getResetPasswordStatusApi,
} from '../../api/client'

type ResetPhase =
  | 'checking'
  | 'invalid'
  | 'expired'
  | 'used'
  | 'unavailable'
  | 'form'
  | 'success'

const MIN_PASSWORD_LENGTH = 6
const MAX_PASSWORD_LENGTH = 128

function validatePasswordFields(
  password: string,
  confirm: string,
): { password?: string; confirm?: string } {
  const errors: { password?: string; confirm?: string } = {}
  if (!password) errors.password = 'Password is required.'
  else if (password.length < MIN_PASSWORD_LENGTH)
    errors.password = `Password must be at least ${MIN_PASSWORD_LENGTH} characters.`
  else if (password.length > MAX_PASSWORD_LENGTH)
    errors.password = `Password must be at most ${MAX_PASSWORD_LENGTH} characters.`
  if (!confirm) errors.confirm = 'Confirm your password.'
  else if (!errors.password && confirm !== password)
    errors.confirm = 'Passwords do not match.'
  return errors
}

function ResetFrame({ children }: { children: React.ReactNode }) {
  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-slate-950 px-4 py-10">
      <div className="absolute -right-24 -top-24 h-80 w-80 rounded-full bg-blue-600/20 blur-3xl" aria-hidden="true" />
      <div className="absolute -bottom-24 -left-24 h-80 w-80 rounded-full bg-cyan-500/10 blur-3xl" aria-hidden="true" />
      <div className="relative z-10 w-full max-w-md rounded-3xl border border-white/10 bg-white/95 p-8 shadow-2xl">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-blue-600 text-white">
            <ShieldCheck size={22} aria-hidden="true" />
          </div>
          <div>
            <p className="text-lg font-bold text-slate-900">SiteSense</p>
            <p className="text-[10px] font-semibold uppercase tracking-[0.18em] text-slate-400">
              Password Reset
            </p>
          </div>
        </div>
        {children}
      </div>
    </main>
  )
}

function Notice({
  title,
  message,
  loginHref,
  children,
}: {
  title: string
  message: string
  loginHref: string
  children?: React.ReactNode
}) {
  return (
    <div className="text-center">
      <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-amber-50 text-amber-600">
        <ShieldAlert size={24} aria-hidden="true" />
      </div>
      <h1 className="text-xl font-bold text-slate-900">{title}</h1>
      <p className="mt-2 text-sm leading-relaxed text-slate-600">{message}</p>
      {children}
      <a
        href={loginHref}
        className="mt-6 inline-flex items-center gap-1.5 text-sm font-medium text-blue-600 hover:text-blue-700"
      >
        Back to sign in <ArrowRight size={14} aria-hidden="true" />
      </a>
    </div>
  )
}

export default function ResetPassword() {
  const [params] = useState(() => new URLSearchParams(window.location.search))
  const token = params.get('token')
  const [portal, setPortal] = useState<'app' | 'super_admin'>(() =>
    params.get('portal') === 'super_admin' ? 'super_admin' : 'app',
  )
  const [phase, setPhase] = useState<ResetPhase>(() =>
    token ? 'checking' : 'invalid',
  )
  const [statusError, setStatusError] = useState<string | null>(null)
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [fieldErrors, setFieldErrors] = useState<{
    password?: string
    confirm?: string
  }>({})
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)

  const loginHref = portal === 'super_admin' ? '/super-admin' : '/'

  const fetchResetStatus = useCallback(() => {
    if (!token) return Promise.resolve()
    return getResetPasswordStatusApi(token)
      .then(result => {
        if (result.portal === 'super_admin') setPortal('super_admin')
        if (result.status === 'pending') setPhase('form')
        else if (result.status === 'expired') setPhase('expired')
        else if (result.status === 'used') setPhase('used')
        else setPhase('invalid')
      })
      .catch(() => {
        setStatusError(
          'We could not verify this password reset link. Check your connection and try again.',
        )
        setPhase('unavailable')
      })
  }, [token])

  useEffect(() => {
    if (!token) return
    void fetchResetStatus()
  }, [fetchResetStatus, token])

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!token) {
      setPhase('invalid')
      return
    }
    const errors = validatePasswordFields(password, confirm)
    setFieldErrors(errors)
    if (errors.password || errors.confirm) return

    setSubmitting(true)
    setSubmitError(null)
    try {
      const result = await confirmResetPasswordApi(token, password)
      if (result.portal === 'super_admin') setPortal('super_admin')
      if (typeof window !== 'undefined' && window.history?.replaceState) {
        window.history.replaceState({}, document.title, window.location.pathname)
      }
      setPhase('success')
    } catch (err) {
      if (err instanceof ApiException) {
        if (err.status === 404) setPhase('invalid')
        else if (err.status === 409) setPhase('used')
        else if (err.status === 400 && /expired/i.test(err.message)) setPhase('expired')
        else setSubmitError(err.message)
      } else {
        setSubmitError('Unable to reset password right now. Please try again.')
      }
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <ResetFrame>
      {phase === 'checking' && (
        <div className="py-8 text-center">
          <p className="text-sm font-medium text-slate-600">
            Verifying your password reset link...
          </p>
        </div>
      )}

      {phase === 'invalid' && (
        <Notice
          title="Invalid reset link"
          message="This password reset link is invalid or incomplete. Request a new reset link from the sign-in page."
          loginHref={loginHref}
        />
      )}

      {phase === 'expired' && (
        <Notice
          title="Reset link expired"
          message="This single-use password reset link has expired. Request a fresh link from the sign-in page."
          loginHref={loginHref}
        />
      )}

      {phase === 'used' && (
        <Notice
          title="Reset link already used"
          message="This password reset link has already been used. Sign in with your new password or request another link."
          loginHref={loginHref}
        />
      )}

      {phase === 'unavailable' && (
        <Notice
          title="Verification unavailable"
          message={statusError || 'Could not reach the authentication server.'}
          loginHref={loginHref}
        >
          <button
            type="button"
            onClick={() => {
              setPhase('checking')
              setStatusError(null)
              void fetchResetStatus()
            }}
            className="mt-4 inline-flex items-center rounded-xl bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
          >
            Try again
          </button>
        </Notice>
      )}

      {phase === 'success' && (
        <div className="text-center">
          <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-emerald-50 text-emerald-600">
            <CheckCircle2 size={24} aria-hidden="true" />
          </div>
          <h1 className="text-xl font-bold text-slate-900">Password updated</h1>
          <p className="mt-2 text-sm leading-relaxed text-slate-600">
            Your password has been reset successfully. You can now sign in with your new password.
          </p>
          <a
            href={loginHref}
            className="mt-6 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700"
          >
            Back to sign in <ArrowRight size={16} aria-hidden="true" />
          </a>
        </div>
      )}

      {phase === 'form' && (
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <h1 className="text-xl font-bold text-slate-900">Choose a new password</h1>
            <p className="mt-1 text-sm text-slate-600">
              Set a new password (at least 6 characters) for your {portal === 'super_admin' ? 'Platform Super Admin' : 'SiteSense'} account.
            </p>
          </div>

          <div>
            <label htmlFor="new-reset-password" className="mb-1.5 block text-sm font-medium text-slate-700">
              New password
            </label>
            <div className="relative">
              <input
                id="new-reset-password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                required
                value={password}
                onChange={e => setPassword(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2.5 pr-11 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
              />
              <button
                type="button"
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                onClick={() => setShowPassword(prev => !prev)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-slate-500 hover:bg-slate-100"
              >
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
            {fieldErrors.password && (
              <p className="mt-1 text-xs font-medium text-red-600">{fieldErrors.password}</p>
            )}
          </div>

          <div>
            <label htmlFor="confirm-reset-password" className="mb-1.5 block text-sm font-medium text-slate-700">
              Confirm password
            </label>
            <input
              id="confirm-reset-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              required
              value={confirm}
              onChange={e => setConfirm(e.target.value)}
              className="w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/15"
            />
            {fieldErrors.confirm && (
              <p className="mt-1 text-xs font-medium text-red-600">{fieldErrors.confirm}</p>
            )}
          </div>

          {submitError && (
            <p role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              {submitError}
            </p>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-xl bg-blue-600 px-4 py-3 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
          >
            {submitting ? 'Updating password...' : 'Reset password'}
          </button>
        </form>
      )}
    </ResetFrame>
  )
}
