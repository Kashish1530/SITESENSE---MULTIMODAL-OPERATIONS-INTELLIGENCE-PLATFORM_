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
  acceptInvitationApi,
  ApiException,
  getInvitationStatusApi,
} from '../../api/client'

/**
 * Invitation acceptance page rendered at /auth/setup?token=<single-use token>.
 *
 * Security rules:
 * - The token is read from the URL once, sent only to the invitation status
 *   and acceptance endpoints, and never written to browser storage or logs.
 * - Unknown or failed states fail closed: no password form is rendered.
 * - After successful acceptance the token is stripped from the URL so it
 *   cannot be replayed from browser history.
 */

type InvitationPhase =
  | 'checking'
  | 'invalid'
  | 'expired'
  | 'accepted'
  | 'revoked'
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

function SetupFrame({ children }: { children: React.ReactNode }) {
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
              Account setup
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
  children,
}: {
  title: string
  message: string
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
        href="/"
        className="mt-6 inline-flex items-center gap-1.5 text-sm font-medium text-blue-600 hover:text-blue-700"
      >
        Back to sign in <ArrowRight size={14} aria-hidden="true" />
      </a>
    </div>
  )
}

function phaseForStatus(status: string): InvitationPhase {
  // Unknown or revoked statuses fail closed: no actionable password form.
  if (status === 'pending') return 'form'
  if (status === 'expired') return 'expired'
  if (status === 'accepted') return 'accepted'
  return 'revoked'
}

export default function AccountSetup() {
  const [token] = useState(() =>
    new URLSearchParams(window.location.search).get('token'),
  )
  // No token means the link is malformed: start in the terminal invalid state
  // so the effect never needs to set state synchronously on mount.
  const [phase, setPhase] = useState<InvitationPhase>(() =>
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
  const [activatedEmail, setActivatedEmail] = useState<string | null>(null)

  const fetchInvitationStatus = useCallback(() => {
    // State updates happen only inside promise callbacks, never during the
    // synchronous body of the mount effect.
    if (!token) return Promise.resolve()
    return getInvitationStatusApi(token)
      .then(result => {
        setPhase(phaseForStatus(result.status))
      })
      .catch(() => {
        setStatusError(
          'We could not verify your invitation. Check your connection and try again.',
        )
        setPhase('unavailable')
      })
  }, [token])

  useEffect(() => {
    if (!token) return
    void fetchInvitationStatus()
  }, [fetchInvitationStatus, token])

  function handleRetry() {
    setPhase('checking')
    setStatusError(null)
    void fetchInvitationStatus()
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!token || submitting) return

    const errors = validatePasswordFields(password, confirm)
    setFieldErrors(errors)
    if (Object.keys(errors).length > 0) return

    setSubmitError(null)
    setSubmitting(true)
    try {
      const result = await acceptInvitationApi(token, password)
      // The token is single-use and now consumed: strip it from the URL so it
      // cannot be replayed from browser history.
      try {
        window.history.replaceState({}, '', window.location.pathname)
      } catch {
        // Best effort only; the token has already been consumed server-side.
      }
      setActivatedEmail(result.email ?? null)
      setPhase('success')
    } catch (error) {
      if (error instanceof ApiException) {
        if (error.status === 404) {
          setPhase('invalid')
          return
        }
        if (error.status === 409) {
          setPhase('accepted')
          return
        }
        if (error.status === 400 && /expired/i.test(error.message)) {
          setPhase('expired')
          return
        }
        setSubmitError(
          error.message || 'The invitation could not be accepted. Please try again.',
        )
      } else {
        setSubmitError(
          'We could not reach the server. Check your connection and try again.',
        )
      }
    } finally {
      setSubmitting(false)
    }
  }

  let content: React.ReactNode

  if (phase === 'checking') {
    content = (
      <div className="py-8 text-center" role="status">
        <div className="mx-auto mb-3 h-6 w-6 animate-spin rounded-full border-2 border-slate-200 border-t-blue-600" aria-hidden="true" />
        <p className="text-sm text-slate-600">Checking your invitation…</p>
      </div>
    )
  } else if (phase === 'invalid') {
    content = (
      <Notice
        title="Invitation link invalid"
        message="This invitation link is not valid. It may have been mistyped or already replaced. Ask your platform administrator to send a new invitation."
      />
    )
  } else if (phase === 'expired') {
    content = (
      <Notice
        title="Invitation expired"
        message="This invitation has expired and can no longer be used. Ask your platform administrator to send a new one."
      />
    )
  } else if (phase === 'accepted') {
    content = (
      <Notice
        title="Invitation already used"
        message="This invitation has already been accepted and cannot be used again. If this was not you, contact your platform administrator. Otherwise, sign in to continue."
      />
    )
  } else if (phase === 'revoked') {
    content = (
      <Notice
        title="Invitation no longer valid"
        message="This invitation has been revoked or replaced and can no longer be used. Ask your platform administrator to send a new one."
      />
    )
  } else if (phase === 'unavailable') {
    content = (
      <div className="text-center">
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-amber-50 text-amber-600">
          <ShieldAlert size={24} aria-hidden="true" />
        </div>
        <h1 className="text-xl font-bold text-slate-900">
          Unable to check invitation
        </h1>
        <p className="mt-2 text-sm leading-relaxed text-slate-600">{statusError}</p>
        <button
          type="button"
          onClick={handleRetry}
          className="mt-5 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
        >
          Try again
        </button>
        <div>
          <a
            href="/"
            className="mt-6 inline-flex items-center gap-1.5 text-sm font-medium text-blue-600 hover:text-blue-700"
          >
            Back to sign in <ArrowRight size={14} aria-hidden="true" />
          </a>
        </div>
      </div>
    )
  } else if (phase === 'success') {
    content = (
      <div className="text-center">
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-emerald-50 text-emerald-600">
          <CheckCircle2 size={26} aria-hidden="true" />
        </div>
        <h1 className="text-xl font-bold text-slate-900">Account activated</h1>
        <p className="mt-2 text-sm leading-relaxed text-slate-600">
          Your SiteSense account is ready. You can now sign in with your new
          password.
        </p>
        {activatedEmail && (
          <p className="mt-2 text-sm font-medium text-slate-700">
            {activatedEmail}
          </p>
        )}
        <a
          href="/"
          className="mt-6 inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700"
        >
          Continue to sign in <ArrowRight size={14} aria-hidden="true" />
        </a>
      </div>
    )
  } else {
    content = (
      <>
        <h1 className="text-xl font-bold text-slate-900">
          Set up your company admin account
        </h1>
        <p className="mt-2 text-sm leading-relaxed text-slate-600">
          You&rsquo;ve been invited to administer a SiteSense company. Choose a
          password to activate your account.
        </p>
        <form onSubmit={handleSubmit} noValidate className="mt-6 grid gap-4">
          <div>
            <label
              htmlFor="setup-password"
              className="block text-sm font-medium text-slate-700"
            >
              Password
            </label>
            <div className="relative mt-1">
              <input
                id="setup-password"
                name="password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                value={password}
                onChange={event => setPassword(event.target.value)}
                aria-invalid={Boolean(fieldErrors.password)}
                aria-describedby={
                  fieldErrors.password ? 'setup-password-error' : 'setup-password-help'
                }
                className="w-full rounded-lg border border-slate-200 px-3 py-2.5 pr-10 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10"
              />
              <button
                type="button"
                onClick={() => setShowPassword(value => !value)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1.5 text-slate-400 hover:text-slate-600"
              >
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
            {fieldErrors.password ? (
              <p
                id="setup-password-error"
                role="alert"
                className="mt-1 text-sm text-red-700"
              >
                {fieldErrors.password}
              </p>
            ) : (
              <p id="setup-password-help" className="mt-1 text-xs text-slate-500">
                At least {MIN_PASSWORD_LENGTH} characters.
              </p>
            )}
          </div>
          <div>
            <label
              htmlFor="setup-confirm"
              className="block text-sm font-medium text-slate-700"
            >
              Confirm password
            </label>
            <input
              id="setup-confirm"
              name="confirmPassword"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              value={confirm}
              onChange={event => setConfirm(event.target.value)}
              aria-invalid={Boolean(fieldErrors.confirm)}
              aria-describedby={
                fieldErrors.confirm ? 'setup-confirm-error' : undefined
              }
              className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-500/10"
            />
            {fieldErrors.confirm && (
              <p
                id="setup-confirm-error"
                role="alert"
                className="mt-1 text-sm text-red-700"
              >
                {fieldErrors.confirm}
              </p>
            )}
          </div>
          {submitError && (
            <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
              {submitError}
            </p>
          )}
          <button
            type="submit"
            disabled={submitting}
            className="mt-1 inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {submitting ? 'Activating…' : 'Activate account'}
            {!submitting && <ArrowRight size={15} aria-hidden="true" />}
          </button>
        </form>
      </>
    )
  }

  return <SetupFrame>{content}</SetupFrame>
}
