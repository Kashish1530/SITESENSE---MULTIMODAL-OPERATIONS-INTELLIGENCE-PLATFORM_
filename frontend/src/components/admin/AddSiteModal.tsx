import { useEffect, useMemo, useState } from 'react'
import { Building2, CheckCircle2, Loader2, X } from 'lucide-react'
import {
  createSiteApi,
  getStoredAccessToken,
  getUsersDirectoryApi,
  type BackendUserRecord,
} from '../../api/client'
import type { DemoSite, DemoUser } from '../../data/users'
import LocationFields from '../common/LocationFields'

type AddSiteModalProps = {
  isOpen: boolean
  onClose: () => void
  onCreated?: (site: DemoSite) => void
  users?: DemoUser[]
}

export default function AddSiteModal({
  isOpen,
  onClose,
  onCreated,
  users = [],
}: AddSiteModalProps) {
  const [name, setName] = useState('')
  const [type, setType] = useState<'warehouse' | 'construction'>('warehouse')
  const [supervisorName, setSupervisorName] = useState('')
  const [fetchedUsers, setFetchedUsers] = useState<Array<{ id: string; name: string; role: string; isActive: boolean }>>([])
  const [city, setCity] = useState('')
  const [state, setState] = useState('')
  const [country, setCountry] = useState('')
  const [pincode, setPincode] = useState('')
  const [isActive, setIsActive] = useState(true)

  const [isSubmitting, setIsSubmitting] = useState(false)
  const [errorMessage, setErrorMessage] = useState('')
  const [successMessage, setSuccessMessage] = useState('')

  useEffect(() => {
    if (!isOpen) return
    setErrorMessage('')
    setSuccessMessage('')
    if (users.length === 0 && getStoredAccessToken()) {
      let active = true
      getUsersDirectoryApi()
        .then((res: BackendUserRecord[]) => {
          if (active) {
            setFetchedUsers(
              res.map((u) => ({
                id: u.id,
                name: u.name,
                role: String(u.role || 'field'),
                isActive: u.is_active !== false,
              })),
            )
          }
        })
        .catch(() => {})
      return () => {
        active = false
      }
    }
  }, [isOpen, users.length])

  const supervisorOptions = useMemo(() => {
    const source = users.length > 0 ? users : fetchedUsers
    const seen = new Set<string>()
    return source
      .filter((u) => {
        const r = String(u.role || '').toLowerCase()
        return u.isActive !== false && ['manager', 'supervisor', 'admin', 'reviewer'].includes(r)
      })
      .sort((a, b) => {
        const rank = (role: string) =>
          role === 'manager' ? 0 : role === 'supervisor' ? 1 : role === 'reviewer' ? 2 : 3
        return rank(String(a.role || '').toLowerCase()) - rank(String(b.role || '').toLowerCase())
      })
      .filter((u) => {
        const n = (u.name || '').trim()
        if (!n || seen.has(n.toLowerCase())) return false
        seen.add(n.toLowerCase())
        return true
      })
  }, [users, fetchedUsers])

  if (!isOpen) return null

  const resetForm = () => {
    setName('')
    setType('warehouse')
    setSupervisorName('')
    setCity('')
    setState('')
    setCountry('')
    setPincode('')
    setIsActive(true)
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setErrorMessage('')
    setSuccessMessage('')

    const cleanName = name.trim()
    if (!cleanName) {
      setErrorMessage('Site Name is required.')
      return
    }

    if (!getStoredAccessToken()) {
      setErrorMessage(
        'Sign in with a live Admin backend account to save sites directly to the database.',
      )
      return
    }

    setIsSubmitting(true)
    try {
      const created = await createSiteApi({
        name: cleanName,
        type,
        company_id: null,
        user_id: null,
        supervisor_name: supervisorName.trim() || null,
        city: city.trim() || null,
        state: state.trim() || null,
        country: country.trim() || null,
        pincode: pincode.trim() || null,
        active: isActive,
        is_active: isActive,
      })
      setSuccessMessage(`Site "${created.name}" saved to database.`)
      onCreated?.(created)
      resetForm()
      onClose()
    } catch (err: any) {
      setErrorMessage(err?.message || 'Failed to save site to database.')
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/55 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="add-site-modal-title"
    >
      <div className="w-full max-w-2xl overflow-hidden rounded-2xl border border-indigo-100 bg-white shadow-2xl">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600">
              <Building2 className="h-5 w-5" />
            </div>
            <div>
              <h3 id="add-site-modal-title" className="text-lg font-bold text-slate-900">
                Add New Site
              </h3>
              <p className="text-xs text-slate-500">
                Register a new physical site directly in the PostgreSQL sites table
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Add Site modal"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-6">
          {errorMessage && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-700"
            >
              {errorMessage}
            </div>
          )}

          {successMessage && (
            <div
              role="status"
              className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-700"
            >
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{successMessage}</span>
            </div>
          )}

          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block text-xs font-semibold text-slate-700 sm:col-span-2">
              Site Name <span className="text-rose-500">*</span>
              <input
                type="text"
                required
                maxLength={255}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g., Site 10 - North Warehouse Hub"
                className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:bg-white"
              />
            </label>

            <label className="block text-xs font-semibold text-slate-700">
              Site Type <span className="text-rose-500">*</span>
              <select
                value={type}
                onChange={(e) => setType(e.target.value as 'warehouse' | 'construction')}
                className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:bg-white"
              >
                <option value="warehouse">Warehouse</option>
                <option value="construction">Construction</option>
              </select>
            </label>

            <label className="block text-xs font-semibold text-slate-700">
              Site Supervisor (Person In-Charge)
              {supervisorOptions.length > 0 ? (
                <select
                  value={supervisorName}
                  onChange={(e) => setSupervisorName(e.target.value)}
                  className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:bg-white"
                >
                  <option value="">Default to current Admin</option>
                  {supervisorOptions.map((u) => (
                    <option key={u.id} value={u.name}>
                      {u.name} ({u.role})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  maxLength={255}
                  value={supervisorName}
                  onChange={(e) => setSupervisorName(e.target.value)}
                  placeholder="Supervisor / Manager full name"
                  className="mt-1.5 block w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 outline-none focus:border-indigo-500 focus:bg-white"
                />
              )}
            </label>

            <LocationFields
              layout="city-first"
              city={city}
              state={state}
              country={country}
              pincode={pincode}
              cityLabel="City"
              stateLabel="State / Province"
              countryLabel="Country"
              pincodeLabel="Pincode / Postal Code"
              cityPlaceholder="Select city"
              statePlaceholder="Select state / province"
              countryPlaceholder="Select country"
              pincodePlaceholder="e.g., 400001 (auto-fills)"
              onChange={(next) => {
                setCity(next.city)
                setState(next.state)
                setCountry(next.country)
                setPincode(next.pincode)
              }}
            />

            <label className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm font-semibold text-slate-800 sm:col-span-2">
              <input
                type="checkbox"
                checked={isActive}
                onChange={(e) => setIsActive(e.target.checked)}
                className="h-4 w-4 accent-indigo-600"
              />
              <span>Active Site (is_active)</span>
            </label>
          </div>

          <div className="flex items-center justify-end gap-3 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={onClose}
              disabled={isSubmitting}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-60"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-5 py-2 text-sm font-semibold text-white shadow-sm hover:opacity-95 disabled:opacity-60"
            >
              {isSubmitting && <Loader2 className="h-4 w-4 animate-spin" />}
              {isSubmitting ? 'Saving Site...' : 'Save Site'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
