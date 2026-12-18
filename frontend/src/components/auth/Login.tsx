
import { useState, type FormEvent } from 'react'
import {
    Activity,
    ArrowLeft,
    ArrowRight,
    CheckCircle2,
    Eye,
    EyeOff,
    LockKeyhole,
    Mail,
} from 'lucide-react'
import { forgotPasswordApi } from '../../api/client'
import ThreeBackground from './ThreeBackground'

type LoginProps = {
    onLogin: (identifier: string, password: string) => void
    onForgotPassword?: (identifier: string) => Promise<{ message?: string } | void>
    error: string
    isLoading?: boolean
}

export default function Login({ onLogin, onForgotPassword, error, isLoading = false }: LoginProps) {
    const [identifier, setIdentifier] = useState('')
    const [password, setPassword] = useState('')
    const [showPassword, setShowPassword] = useState(false)
    const [forgotMode, setForgotMode] = useState(false)
    const [resetIdentifier, setResetIdentifier] = useState('')
    const [resetSubmitting, setResetSubmitting] = useState(false)
    const [resetError, setResetError] = useState('')
    const [resetNotice, setResetNotice] = useState('')

    function handleSubmit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        onLogin(identifier, password)
    }

    function openForgotMode() {
        setResetIdentifier(identifier)
        setResetError('')
        setResetNotice('')
        setForgotMode(true)
    }

    function closeForgotMode() {
        setResetError('')
        setResetNotice('')
        setForgotMode(false)
    }

    async function handleForgotSubmit(event: FormEvent<HTMLFormElement>) {
        event.preventDefault()
        const trimmed = resetIdentifier.trim()
        if (!trimmed) {
            setResetError('Please enter your email or Employee ID.')
            return
        }
        setResetSubmitting(true)
        setResetError('')
        setResetNotice('')
        try {
            const res = onForgotPassword
                ? await onForgotPassword(trimmed)
                : await forgotPasswordApi(trimmed)
            setResetNotice(
                res?.message ||
                    'If an account matches those details, a password reset approval request has been submitted.',
            )
        } catch (err: any) {
            setResetError(err?.message || 'Unable to process password reset request right now.')
        } finally {
            setResetSubmitting(false)
        }
    }

    return (
        <main className="relative flex min-h-screen items-center justify-center overflow-hidden bg-slate-950 px-4 py-10">
            {/* Interactive 3D Objects Roaming Canvas */}
            <ThreeBackground />

            {/* Elevated Login Card with Glassmorphic Accent */}
            <div className="relative z-10 grid w-full max-w-5xl overflow-hidden rounded-3xl border border-white/10 bg-white/95 shadow-2xl backdrop-blur-xl transition lg:grid-cols-2">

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

                <section className="flex flex-col justify-center px-6 py-10 sm:px-12 lg:px-14">
                    {/* Mobile-only brand header: the desktop branding panel (left)
                        is hidden below lg, so carry the logo + title to the top */}
                    <div className="mb-8 flex items-center gap-3 lg:hidden">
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
                        <h2 className="text-2xl font-bold text-slate-900">
                            {forgotMode ? 'Reset your password' : 'Company login'}
                        </h2>
                        <p className="mt-1.5 text-sm text-slate-600">
                            {forgotMode
                                ? 'Enter your registered email or Employee ID to send a password reset approval request to your Admin (or Super Admin for Admin accounts).'
                                : 'Enter your account details to access your workspace.'}
                        </p>
                    </div>

                    {forgotMode ? (
                        <form onSubmit={handleForgotSubmit} className="mt-8 space-y-5">
                            <div>
                                <label
                                    htmlFor="reset-identifier"
                                    className="mb-2 block text-sm font-medium text-slate-700"
                                >
                                    Email or Employee ID
                                </label>

                                <div className="relative">
                                    <Mail
                                        size={18}
                                        className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"
                                    />
                                    <input
                                        id="reset-identifier"
                                        type="text"
                                        autoComplete="username"
                                        required
                                        value={resetIdentifier}
                                        onChange={(event) => setResetIdentifier(event.target.value)}
                                        placeholder="Enter email or employee ID"
                                        className="w-full rounded-xl border border-slate-200 bg-white py-3 pl-11 pr-4 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-blue-500 focus:ring-4 focus:ring-blue-500/10"
                                    />
                                </div>
                            </div>

                            {resetError && (
                                <div
                                    role="alert"
                                    className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
                                >
                                    {resetError}
                                </div>
                            )}

                            {resetNotice && (
                                <div
                                    role="status"
                                    className="flex items-start gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"
                                >
                                    <CheckCircle2 size={18} className="mt-0.5 shrink-0 text-emerald-600" />
                                    <span>{resetNotice}</span>
                                </div>
                            )}

                            <button
                                type="submit"
                                disabled={resetSubmitting}
                                className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 py-3.5 text-sm font-semibold text-white shadow-lg shadow-blue-600/20 transition hover:bg-blue-700 active:scale-[0.99] disabled:cursor-not-allowed disabled:opacity-60"
                            >
                                {resetSubmitting ? 'Submitting request...' : 'Request password reset'}
                                <ArrowRight size={17} />
                            </button>

                            <button
                                type="button"
                                onClick={closeForgotMode}
                                className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-slate-200 bg-white py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
                            >
                                <ArrowLeft size={16} />
                                Back to sign in
                            </button>
                        </form>
                    ) : (
                        <form onSubmit={handleSubmit} className="mt-8 space-y-5">
                            <div>
                                <label
                                    htmlFor="identifier"
                                    className="mb-2 block text-sm font-medium text-slate-700"
                                >
                                    Email or Employee ID
                                </label>

                                <div className="relative">
                                    <Mail
                                        size={18}
                                        className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"
                                    />
                                    <input
                                        id="identifier"
                                        type="text"
                                        autoComplete="username"
                                        required
                                        value={identifier}
                                        onChange={(event) => setIdentifier(event.target.value)}
                                        placeholder="Enter email or employee ID"
                                        className="w-full rounded-xl border border-slate-200 bg-white py-3 pl-11 pr-4 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-blue-500 focus:ring-4 focus:ring-blue-500/10"
                                    />
                                </div>
                            </div>

                            <div>
                                <div className="mb-2 flex items-center justify-between gap-2">
                                    <label
                                        htmlFor="password"
                                        className="block text-sm font-medium text-slate-700"
                                    >
                                        Password
                                    </label>
                                    <button
                                        type="button"
                                        onClick={openForgotMode}
                                        className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs font-semibold text-blue-700 transition hover:bg-blue-100"
                                    >
                                        Forgot password?
                                    </button>
                                </div>

                                <div className="relative">
                                    <LockKeyhole
                                        size={18}
                                        className="absolute left-3.5 top-1/2 -translate-y-1/2 text-slate-400"
                                    />
                                    <input
                                        id="password"
                                        type={showPassword ? 'text' : 'password'}
                                        autoComplete="current-password"
                                        required
                                        value={password}
                                        onChange={(event) => setPassword(event.target.value)}
                                        placeholder="Enter your password"
                                        className="w-full rounded-xl border border-slate-200 bg-white py-3 pl-11 pr-12 text-sm text-slate-900 outline-none transition placeholder:text-slate-400 focus:border-blue-500 focus:ring-4 focus:ring-blue-500/10"
                                    />
                                    <button
                                        type="button"
                                        onClick={() => setShowPassword(!showPassword)}
                                        className="absolute right-3.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700"
                                        aria-label={showPassword ? 'Hide password' : 'Show password'}
                                    >
                                        {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                                    </button>
                                </div>
                            </div>

                            {error && (
                                <div
                                    role="alert"
                                    className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700"
                                >
                                    {error}
                                </div>
                            )}

                            <button
                                type="submit"
                                disabled={isLoading}
                                className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 py-3.5 text-sm font-semibold text-white shadow-lg shadow-blue-600/20 transition hover:bg-blue-700 active:scale-[0.99] disabled:opacity-60 disabled:cursor-not-allowed"
                            >
                                {isLoading ? 'Connecting to SiteSense...' : 'Sign in'}
                                <ArrowRight size={17} />
                            </button>
                        </form>
                    )}

                    <p className="mt-8 text-center text-xs text-slate-400">
                        © 2026 SiteSense. All rights reserved.
                    </p>
                </section>
            </div>
        </main>
    )
}
