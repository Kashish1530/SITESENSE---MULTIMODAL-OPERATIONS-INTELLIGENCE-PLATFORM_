import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import LocationFields from '../../src/components/common/LocationFields'

function Harness() {
  const [loc, setLoc] = useState({
    country: '',
    state: '',
    city: '',
    pincode: '',
  })
  return (
    <LocationFields
      country={loc.country}
      state={loc.state}
      city={loc.city}
      pincode={loc.pincode}
      onChange={setLoc}
    />
  )
}

describe('LocationFields dropdowns & pincode auto-fill', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  afterEach(() => {
    cleanup()
  })

  it('cascades Country -> State -> City via dropdown buttons', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.includes('/locations/countries')) {
        return new Response(
          JSON.stringify({
            items: [
              { name: 'India', iso2: 'IN', iso3: 'IND' },
              { name: 'United States', iso2: 'US', iso3: 'USA' },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      if (url.includes('/locations/states')) {
        return new Response(
          JSON.stringify({
            country: 'India',
            iso2: 'IN',
            items: [{ name: 'Maharashtra', iso2: 'MH' }],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      if (url.includes('/locations/cities')) {
        return new Response(
          JSON.stringify({
            country: 'India',
            state: 'Maharashtra',
            items: [{ name: 'Pune' }, { name: 'Mumbai' }],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      return new Response(JSON.stringify({}), { status: 404 })
    })

    render(<Harness />)

    fireEvent.click(screen.getByTitle('Browse Country'))
    await waitFor(() => {
      expect(screen.getByRole('option', { name: /India/i })).toBeInTheDocument()
    })
    fireEvent.click(screen.getByRole('option', { name: /India/i }))

    expect((screen.getByLabelText(/^Country/i) as HTMLInputElement).value).toBe('India')

    await waitFor(() => {
      fireEvent.click(screen.getByTitle('Browse State'))
      expect(screen.getByRole('option', { name: /Maharashtra/i })).toBeInTheDocument()
    })
    fireEvent.click(screen.getByRole('option', { name: /Maharashtra/i }))

    expect((screen.getByLabelText(/^State/i) as HTMLInputElement).value).toBe('Maharashtra')

    await waitFor(() => {
      fireEvent.click(screen.getByTitle('Browse City'))
      expect(screen.getByRole('option', { name: /^Pune$/i })).toBeInTheDocument()
    })
    fireEvent.click(screen.getByRole('option', { name: /^Pune$/i }))

    expect((screen.getByLabelText(/^City/i) as HTMLInputElement).value).toBe('Pune')
  })

  it('auto-fills Country, State, and City when entering a pincode', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.includes('/locations/countries')) {
        return new Response(
          JSON.stringify({ items: [{ name: 'India', iso2: 'IN', iso3: 'IND' }] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      if (url.includes('/locations/lookup-pincode')) {
        return new Response(
          JSON.stringify({
            found: true,
            pincode: '411001',
            country: 'India',
            country_iso2: 'IN',
            state: 'Maharashtra',
            state_iso2: 'MH',
            city: 'Pune',
            source: 'pgeocode',
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      if (url.includes('/locations/states')) {
        return new Response(
          JSON.stringify({ items: [{ name: 'Maharashtra', iso2: 'MH' }] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      if (url.includes('/locations/cities')) {
        return new Response(
          JSON.stringify({ items: [{ name: 'Pune' }] }),
          { status: 200, headers: { 'Content-Type': 'application/json' } },
        )
      }
      return new Response(JSON.stringify({}), { status: 404 })
    })

    render(<Harness />)

    const pinInput = screen.getByLabelText(/Pincode/i)
    fireEvent.change(pinInput, { target: { value: '411001' } })
    fireEvent.click(screen.getByRole('button', { name: 'Auto-fill location' }))

    await waitFor(() => {
      expect((screen.getByLabelText(/^Country/i) as HTMLInputElement).value).toBe('India')
      expect((screen.getByLabelText(/^State/i) as HTMLInputElement).value).toBe('Maharashtra')
      expect((screen.getByLabelText(/^City/i) as HTMLInputElement).value).toBe('Pune')
    })
  })
})
