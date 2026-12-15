import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { Check, ChevronDown, Loader2, MapPin, Search } from 'lucide-react'
import {
  getCitiesApi,
  getCountriesApi,
  getStatesApi,
  lookupPincodeApi,
} from '../../api/client'

export type LocationValue = {
  country: string
  state: string
  city: string
  pincode: string
}

type LocationFieldsProps = {
  country: string
  state: string
  city: string
  pincode: string
  onChange: (next: LocationValue) => void
  countryLabel?: string
  stateLabel?: string
  cityLabel?: string
  pincodeLabel?: string
  countryPlaceholder?: string
  statePlaceholder?: string
  cityPlaceholder?: string
  pincodePlaceholder?: string
  required?: boolean
  errors?: Partial<Record<'country' | 'state' | 'city' | 'pincode', string>>
  inputClassName?: string
  labelTextClassName?: string
  layout?: 'country-first' | 'city-first'
}

type DropdownOption = {
  value: string
  subtitle?: string
}

type SearchableLocationDropdownProps = {
  label: string
  value: string
  options: DropdownOption[]
  loading?: boolean
  placeholder?: string
  required?: boolean
  error?: string
  emptyHint: string
  inputClassName?: string
  labelTextClassName?: string
  onSelect: (nextValue: string) => void
  onInputChange: (nextValue: string) => void
}

const DEFAULT_INPUT_CLASS =
  'w-full rounded-xl border border-slate-200 bg-slate-50 py-2.5 pl-3.5 pr-9 text-sm text-slate-900 outline-none transition focus:border-indigo-500 focus:bg-white focus:ring-2 focus:ring-indigo-500/15'

function SearchableLocationDropdown({
  label,
  value,
  options,
  loading = false,
  placeholder,
  required = false,
  error,
  emptyHint,
  inputClassName,
  labelTextClassName,
  onSelect,
  onInputChange,
}: SearchableLocationDropdownProps) {
  const [isOpen, setIsOpen] = useState(false)
  const [dropdownSearch, setDropdownSearch] = useState('')
  const [openedByButton, setOpenedByButton] = useState(false)
  const containerRef = useRef<HTMLDivElement | null>(null)
  const listboxId = useId()
  const inputId = useId()

  useEffect(() => {
    if (!isOpen) return
    const handleOutsideClick = (event: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setIsOpen(false)
        setDropdownSearch('')
        setOpenedByButton(false)
      }
    }
    document.addEventListener('mousedown', handleOutsideClick)
    return () => document.removeEventListener('mousedown', handleOutsideClick)
  }, [isOpen])

  const effectiveQuery = openedByButton ? dropdownSearch : dropdownSearch || value
  const filteredOptions = useMemo(() => {
    const q = effectiveQuery.trim().toLowerCase()
    const matches = q
      ? options.filter(
          (opt) =>
            opt.value.toLowerCase().includes(q) ||
            (opt.subtitle && opt.subtitle.toLowerCase().includes(q)),
        )
      : options
    return matches.slice(0, 250)
  }, [options, effectiveQuery])

  const hasMore = useMemo(() => {
    const q = effectiveQuery.trim().toLowerCase()
    const total = q
      ? options.filter(
          (opt) =>
            opt.value.toLowerCase().includes(q) ||
            (opt.subtitle && opt.subtitle.toLowerCase().includes(q)),
        ).length
      : options.length
    return total > 250
  }, [options, effectiveQuery])

  const baseClass = inputClassName || DEFAULT_INPUT_CLASS

  return (
    <div ref={containerRef} className="relative block">
      <label
        htmlFor={inputId}
        className={labelTextClassName || 'mb-1.5 block text-xs font-semibold text-slate-700'}
      >
        {label}
        {required && <span className="ml-0.5 text-rose-500">*</span>}
      </label>
      <div className="relative">
        <input
          id={inputId}
          type="text"
          role="combobox"
          aria-expanded={isOpen}
          aria-controls={listboxId}
          aria-autocomplete="list"
          required={required}
          maxLength={100}
          value={value}
          placeholder={placeholder}
          onFocus={() => {
            setOpenedByButton(false)
            setDropdownSearch('')
          }}
          onChange={(e) => {
            const nextVal = e.target.value
            setOpenedByButton(false)
            setDropdownSearch(nextVal)
            if (!isOpen && options.length > 0) {
              setIsOpen(true)
            }
            onInputChange(nextVal)
          }}
          onKeyDown={(e) => {
            if (e.key === 'ArrowDown') {
              setOpenedByButton(true)
              setIsOpen(true)
            } else if (e.key === 'Escape') {
              setIsOpen(false)
            }
          }}
          className={`${baseClass} pr-9 ${error ? 'border-red-300 bg-red-50/40' : ''}`}
        />
        <button
          type="button"
          tabIndex={-1}
          title={`Browse ${label}`}
          aria-label="Open options list"
          onClick={() => {
            setIsOpen((prev) => {
              const next = !prev
              if (next) {
                setOpenedByButton(true)
                setDropdownSearch('')
              }
              return next
            })
          }}
          className="absolute right-1.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-200/70 hover:text-slate-700"
        >
          {loading ? (
            <Loader2 className="h-4 w-4 animate-spin text-indigo-500" />
          ) : (
            <ChevronDown
              className={`h-4 w-4 transition-transform ${isOpen ? 'rotate-180 text-indigo-600' : ''}`}
            />
          )}
        </button>
      </div>

      {error && <span className="mt-1 block text-xs font-medium text-red-600">{error}</span>}

      {isOpen && (
        <div
          id={listboxId}
          role="listbox"
          aria-label={`${label} options`}
          className="absolute left-0 right-0 z-50 mt-1.5 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
        >
          <div className="flex items-center gap-2 border-b border-slate-100 bg-slate-50/80 px-2.5 py-2">
            <Search className="h-3.5 w-3.5 shrink-0 text-slate-400" />
            <input
              type="text"
              value={dropdownSearch}
              onChange={(e) => {
                setOpenedByButton(true)
                setDropdownSearch(e.target.value)
              }}
              placeholder={`Search ${label.toLowerCase()}...`}
              className="w-full bg-transparent text-xs text-slate-800 outline-none placeholder:text-slate-400"
            />
          </div>

          <div className="max-h-52 overflow-y-auto py-1">
            {loading && options.length === 0 ? (
              <div className="flex items-center gap-2 px-3 py-3 text-xs text-slate-500">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-500" />
                <span>Loading options...</span>
              </div>
            ) : filteredOptions.length === 0 ? (
              <div className="px-3 py-2.5 text-xs text-slate-500">{emptyHint}</div>
            ) : (
              <>
                {filteredOptions.map((opt) => {
                  const selected = opt.value.toLowerCase() === value.trim().toLowerCase()
                  return (
                    <button
                      key={`${opt.value}-${opt.subtitle || ''}`}
                      type="button"
                      role="option"
                      aria-selected={selected}
                      onMouseDown={(e) => e.preventDefault()}
                      onClick={() => {
                        onSelect(opt.value)
                        setIsOpen(false)
                        setDropdownSearch('')
                        setOpenedByButton(false)
                      }}
                      className={`flex w-full items-center justify-between px-3 py-2 text-left text-xs transition ${
                        selected
                          ? 'bg-indigo-50 font-semibold text-indigo-700'
                          : 'text-slate-700 hover:bg-slate-50'
                      }`}
                    >
                      <span className="truncate">{opt.value}</span>
                      <span className="flex items-center gap-1.5">
                        {opt.subtitle && (
                          <span className="text-[11px] font-mono text-slate-400">{opt.subtitle}</span>
                        )}
                        {selected && <Check className="h-3.5 w-3.5 text-indigo-600" />}
                      </span>
                    </button>
                  )
                })}
                {hasMore && (
                  <div className="border-t border-slate-100 px-3 py-1.5 text-[11px] text-slate-400">
                    Showing first 250 results — type to narrow search
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

export default function LocationFields({
  country,
  state,
  city,
  pincode,
  onChange,
  countryLabel = 'Country',
  stateLabel = 'State',
  cityLabel = 'City',
  pincodeLabel = 'Pincode',
  countryPlaceholder = 'Select country',
  statePlaceholder = 'Select state / region',
  cityPlaceholder = 'Select city',
  pincodePlaceholder = 'Enter pincode to auto-fill',
  required = false,
  errors,
  inputClassName,
  labelTextClassName,
  layout = 'country-first',
}: LocationFieldsProps) {
  const [countries, setCountries] = useState<DropdownOption[]>([])
  const [states, setStates] = useState<DropdownOption[]>([])
  const [cities, setCities] = useState<DropdownOption[]>([])
  const [loadingCountries, setLoadingCountries] = useState(false)
  const [loadingStates, setLoadingStates] = useState(false)
  const [loadingCities, setLoadingCities] = useState(false)

  const [pincodeStatus, setPincodeStatus] = useState<'idle' | 'loading' | 'found' | 'not_found'>('idle')
  const [pincodeNote, setPincodeNote] = useState('')
  const pincodeEditedRef = useRef(false)
  const lastLookupKeyRef = useRef('')

  const latestRef = useRef({ country, state, city, pincode, onChange })
  latestRef.current = { country, state, city, pincode, onChange }

  useEffect(() => {
    let cancelled = false
    setLoadingCountries(true)
    getCountriesApi()
      .then((items) => {
        if (cancelled) return
        setCountries(items.map((c) => ({ value: c.name, subtitle: c.iso2 })))
      })
      .catch(() => {
        // Silent fallback in offline/test environments
      })
      .finally(() => {
        if (!cancelled) setLoadingCountries(false)
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    const cleanCountry = country.trim()
    if (!cleanCountry) {
      setStates([])
      return
    }
    let cancelled = false
    setLoadingStates(true)
    getStatesApi(cleanCountry)
      .then((items) => {
        if (cancelled) return
        setStates(items.map((s) => ({ value: s.name, subtitle: s.iso2 })))
      })
      .catch(() => {
        if (!cancelled) setStates([])
      })
      .finally(() => {
        if (!cancelled) setLoadingStates(false)
      })
    return () => {
      cancelled = true
    }
  }, [country])

  useEffect(() => {
    const cleanCountry = country.trim()
    if (!cleanCountry) {
      setCities([])
      return
    }
    let cancelled = false
    setLoadingCities(true)
    getCitiesApi(cleanCountry, state.trim() || undefined)
      .then((items) => {
        if (cancelled) return
        setCities(items.map((c) => ({ value: c.name })))
      })
      .catch(() => {
        if (!cancelled) setCities([])
      })
      .finally(() => {
        if (!cancelled) setLoadingCities(false)
      })
    return () => {
      cancelled = true
    }
  }, [country, state])

  const runPincodeLookup = async (pinInput: string, countryHint?: string) => {
    const clean = pinInput.trim()
    if (clean.length < 4) return
    const key = `${clean.toLowerCase()}::${(countryHint || '').trim().toLowerCase()}`
    lastLookupKeyRef.current = key
    setPincodeStatus('loading')
    setPincodeNote('')

    try {
      const result = await lookupPincodeApi(clean, countryHint)
      if (lastLookupKeyRef.current !== key) return
      if (result.found) {
        const curr = latestRef.current
        const nextCountry = result.country || curr.country
        const nextState = result.state || curr.state
        const nextCity = result.city || curr.city
        curr.onChange({
          country: nextCountry,
          state: nextState,
          city: nextCity,
          pincode: clean,
        })
        setPincodeStatus('found')
        setPincodeNote(
          [nextCity, nextState, nextCountry].filter(Boolean).join(', '),
        )
      } else {
        setPincodeStatus('not_found')
        setPincodeNote('No postal match found — choose from dropdowns.')
      }
    } catch {
      if (lastLookupKeyRef.current !== key) return
      setPincodeStatus('idle')
      setPincodeNote('')
    }
  }

  useEffect(() => {
    if (!pincodeEditedRef.current) return
    const clean = pincode.trim()
    if (clean.length < 4) {
      setPincodeStatus('idle')
      setPincodeNote('')
      return
    }
    const timer = window.setTimeout(() => {
      const lookable =
        /^\d{5,6}$/.test(clean) ||
        /^[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}$/i.test(clean) ||
        /^[A-Z]\d[A-Z]\s?\d[A-Z]\d$/i.test(clean)
      if (lookable) {
        void runPincodeLookup(clean, latestRef.current.country)
      }
    }, 350)
    return () => window.clearTimeout(timer)
  }, [pincode])

  const handleCountrySelect = (nextCountry: string) => {
    const changed = nextCountry.trim().toLowerCase() !== country.trim().toLowerCase()
    onChange({
      country: nextCountry,
      state: changed ? '' : state,
      city: changed ? '' : city,
      pincode,
    })
  }

  const handleStateSelect = (nextState: string) => {
    const changed = nextState.trim().toLowerCase() !== state.trim().toLowerCase()
    onChange({
      country,
      state: nextState,
      city: changed ? '' : city,
      pincode,
    })
  }

  const countryControl = (
    <SearchableLocationDropdown
      key="country-field"
      label={countryLabel}
      value={country}
      options={countries}
      loading={loadingCountries}
      placeholder={countryPlaceholder}
      required={required}
      error={errors?.country}
      emptyHint="No matching countries found."
      inputClassName={inputClassName}
      labelTextClassName={labelTextClassName}
      onSelect={handleCountrySelect}
      onInputChange={(nextCountry) =>
        onChange({ country: nextCountry, state, city, pincode })
      }
    />
  )

  const stateControl = (
    <SearchableLocationDropdown
      key="state-field"
      label={stateLabel}
      value={state}
      options={states}
      loading={loadingStates}
      placeholder={statePlaceholder}
      required={required}
      error={errors?.state}
      emptyHint={country.trim() ? 'No states found — type manually or search.' : 'Select a country first or enter pincode.'}
      inputClassName={inputClassName}
      labelTextClassName={labelTextClassName}
      onSelect={handleStateSelect}
      onInputChange={(nextState) =>
        onChange({ country, state: nextState, city, pincode })
      }
    />
  )

  const cityControl = (
    <SearchableLocationDropdown
      key="city-field"
      label={cityLabel}
      value={city}
      options={cities}
      loading={loadingCities}
      placeholder={cityPlaceholder}
      required={required}
      error={errors?.city}
      emptyHint={country.trim() ? 'No matching cities — type city name directly.' : 'Select country & state or enter pincode.'}
      inputClassName={inputClassName}
      labelTextClassName={labelTextClassName}
      onSelect={(nextCity) =>
        onChange({ country, state, city: nextCity, pincode })
      }
      onInputChange={(nextCity) =>
        onChange({ country, state, city: nextCity, pincode })
      }
    />
  )

  const pincodeInputId = useId()
  const pincodeBaseClass = inputClassName || DEFAULT_INPUT_CLASS
  const pincodeControl = (
    <div key="pincode-field" className="block">
      <label
        htmlFor={pincodeInputId}
        className={labelTextClassName || 'mb-1.5 block text-xs font-semibold text-slate-700'}
      >
        {pincodeLabel}
        {required && <span className="ml-0.5 text-rose-500">*</span>}
      </label>
      <div className="relative">
        <input
          id={pincodeInputId}
          type="text"
          required={required}
          maxLength={20}
          value={pincode}
          placeholder={pincodePlaceholder}
          onChange={(e) => {
            pincodeEditedRef.current = true
            setPincodeStatus('idle')
            setPincodeNote('')
            onChange({ country, state, city, pincode: e.target.value })
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && pincode.trim().length >= 3) {
              e.preventDefault()
              pincodeEditedRef.current = true
              void runPincodeLookup(pincode, country)
            }
          }}
          className={`${pincodeBaseClass} pr-20 ${errors?.pincode ? 'border-red-300 bg-red-50/40' : ''}`}
        />
        <button
          type="button"
          onClick={() => {
            pincodeEditedRef.current = true
            void runPincodeLookup(pincode, country)
          }}
          disabled={pincodeStatus === 'loading' || pincode.trim().length < 3}
          title="Auto-fill Country, State & City from postal code"
          aria-label="Auto-fill location"
          className="absolute right-1.5 top-1/2 inline-flex h-7 -translate-y-1/2 items-center gap-1 rounded-lg bg-indigo-50 px-2 text-[11px] font-semibold text-indigo-700 transition hover:bg-indigo-100 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {pincodeStatus === 'loading' ? (
            <Loader2 className="h-3 w-3 animate-spin" />
          ) : (
            <MapPin className="h-3 w-3" />
          )}
          <span>Fill</span>
        </button>
      </div>
      {errors?.pincode && (
        <span className="mt-1 block text-xs font-medium text-red-600">{errors.pincode}</span>
      )}
      {pincodeNote && (
        <span
          className={`mt-1 block text-[11px] font-medium ${
            pincodeStatus === 'found' ? 'text-emerald-600' : 'text-slate-500'
          }`}
        >
          {pincodeStatus === 'found' ? `Auto-filled: ${pincodeNote}` : pincodeNote}
        </span>
      )}
    </div>
  )

  if (layout === 'city-first') {
    return (
      <>
        {cityControl}
        {stateControl}
        {countryControl}
        {pincodeControl}
      </>
    )
  }

  return (
    <>
      {countryControl}
      {stateControl}
      {cityControl}
      {pincodeControl}
    </>
  )
}
