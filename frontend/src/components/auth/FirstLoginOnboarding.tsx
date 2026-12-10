import { useState, type FormEvent } from 'react'
import { Eye, EyeOff, ShieldCheck } from 'lucide-react'
import { firstLoginSetupApi } from '../../api/client'
import type { DemoUser } from '../../data/users'

type FirstLoginOnboardingProps = {
  user: DemoUser
  onComplete: (updatedUser: DemoUser) => void
  onLogout: () => void
}

function splitName(fullName: string): { firstName: string; lastName: string } {
  const parts = fullName.trim().split(/\s+/)
  return {
    firstName: parts[0] || '',
    lastName: parts.slice(1).join(' '),
  }
}

export default function FirstLoginOnboarding({ user, onComplete, onLogout }: FirstLoginOnboardingProps) {
  const initial = splitName(user.name)
  const [firstName, setFirstName] = useState(initial.firstName)
  const [lastName, setLastName] = useState(initial.lastName)
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showNewPassword, setShowNewPassword] = useState(false)
  const [showConfirmPassword, setShowConfirmPassword] = useState(false)
  const [gender, setGender] = useState('')
  const [address, setAddress] = useState('')
  const [country, setCountry] = useState('')
  const [state, setState] = useState('')
  const [city, setCity] = useState('')
  const [pincode, setPincode] = useState('')
  const [error, setError] = useState('')
  const [isSubmitting, setIsSubmitting] = useState(false)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')

    if (!firstName.trim()) {
      setError('First name is required.')
      return
    }
    if (newPassword.length < 6) {
      setError('New password must be at least 6 characters.')
      return
    }
    if (newPassword !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }
    if (!gender) {
      setError('Please select a gender.')
      return
    }
    if (!country.trim() || !state.trim() || !city.trim() || !pincode.trim()) {
      setError('Country, state, city, and pincode are required.')
      return
    }

    setIsSubmitting(true)
    try {
      const { user: updatedUser } = await firstLoginSetupApi({
        new_password: newPassword,
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        gender,
        country: country.trim(),
        state: state.trim(),
        city: city.trim(),
        pincode: pincode.trim(),
        ...(address.trim() ? { address: address.trim() } : {}),
      })
      onComplete(updatedUser)
    } catch (err: any) {
      setError(err?.message || 'Unable to complete account setup. Please try again.')
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <main className="flex min-h-screen items-center justify-center bg-gradient-to-br from-[#0c1329] via-[#121a36] to-[#172245] px-4 py-10">
      <section className="w-full max-w-2xl rounded-2xl border border-slate-200/80 bg-white p-6 shadow-2xl sm:p-8">
        <div className="mb-6 flex items-start justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 ring-1 ring-indigo-200">
              <ShieldCheck size={22} />
            </div>
            <div>
              <p className="text-xs font-semibold uppercase tracking-wider text-indigo-600">First-Time Account Setup</p>
              <h1 className="mt-1 text-2xl font-bold text-slate-900">Reset Password &amp; Complete Profile</h1>
              <p className="mt-1 text-sm text-slate-600">
                Welcome, <span className="font-semibold text-slate-900">{user.email}</span>. Set a new password and complete your profile details to continue.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onLogout}
            className="shrink-0 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-50"
          >
            Sign Out
          </button>
        </div>

        <form onSubmit={handleSubmit} noValidate className="grid gap-4 sm:grid-cols-2">
          <label className="block text-sm font-medium text-slate-700">
            First name
            <input
              type="text"
              required
              value={firstName}
              onChange={e => setFirstName(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
            />
          </label>
          <label className="block text-sm font-medium text-slate-700">
            Last name
            <input
              type="text"
              value={lastName}
              onChange={e => setLastName(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
            />
          </label>

          <label className="block text-sm font-medium text-slate-700">
            New password
            <div className="relative mt-1">
              <input
                type={showNewPassword ? 'text' : 'password'}
                autoComplete="new-password"
                required
                value={newPassword}
                onChange={e => setNewPassword(e.target.value)}
                placeholder="Minimum 6 characters"
                className="w-full rounded-xl border border-slate-200 py-2.5 pl-3 pr-11 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
              />
              <button
                type="button"
                aria-label={showNewPassword ? 'Hide new password' : 'Show new password'}
                onClick={() => setShowNewPassword(prev => !prev)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                {showNewPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </label>

          <label className="block text-sm font-medium text-slate-700">
            Confirm password
            <div className="relative mt-1">
              <input
                type={showConfirmPassword ? 'text' : 'password'}
                autoComplete="new-password"
                required
                value={confirmPassword}
                onChange={e => setConfirmPassword(e.target.value)}
                placeholder="Re-enter new password"
                className="w-full rounded-xl border border-slate-200 py-2.5 pl-3 pr-11 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
              />
              <button
                type="button"
                aria-label={showConfirmPassword ? 'Hide confirm password' : 'Show confirm password'}
                onClick={() => setShowConfirmPassword(prev => !prev)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                {showConfirmPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </label>

          <label className="block text-sm font-medium text-slate-700">
            Gender
            <select
              required
              value={gender}
              onChange={e => setGender(e.target.value)}
              className="mt-1 w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
            >
              <option value="">Select gender</option>
              <option value="Male">Male</option>
              <option value="Female">Female</option>
              <option value="Other">Other</option>
            </select>
          </label>

          <label className="block text-sm font-medium text-slate-700">
            Address (optional)
            <input
              type="text"
              value={address}
              onChange={e => setAddress(e.target.value)}
              placeholder="Street, building, or area"
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
            />
          </label>

          <label className="block text-sm font-medium text-slate-700">
            Country
            <input
              type="text"
              required
              value={country}
              onChange={e => setCountry(e.target.value)}
              placeholder="e.g. India"
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
            />
          </label>

          <label className="block text-sm font-medium text-slate-700">
            State
            <input
              type="text"
              required
              value={state}
              onChange={e => setState(e.target.value)}
              placeholder="e.g. Maharashtra"
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
            />
          </label>

          <label className="block text-sm font-medium text-slate-700">
            City
            <input
              type="text"
              required
              value={city}
              onChange={e => setCity(e.target.value)}
              placeholder="e.g. Pune"
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
            />
          </label>

          <label className="block text-sm font-medium text-slate-700">
            Pincode
            <input
              type="text"
              required
              value={pincode}
              onChange={e => setPincode(e.target.value)}
              placeholder="e.g. 411001"
              className="mt-1 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/15"
            />
          </label>

          {error && (
            <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700 sm:col-span-2">
              {error}
            </p>
          )}

          <div className="flex justify-end pt-2 sm:col-span-2">
            <button
              type="submit"
              disabled={isSubmitting}
              className="w-full rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:from-indigo-700 hover:to-violet-700 disabled:opacity-60 sm:w-auto"
            >
              {isSubmitting ? 'Saving...' : 'Save & Continue to Workspace'}
            </button>
          </div>
        </form>
      </section>
    </main>
  )
}
