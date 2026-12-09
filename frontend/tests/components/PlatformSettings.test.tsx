import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import PlatformSettingsPage from '../../src/components/platform/PlatformSettings'
import type { PlatformSettings } from '../../src/data/platformSettings'
import {
  arePlatformSettingsEqual,
  getDefaultPlatformSettings,
} from '../../src/data/platformSettings'

const actor = { id: 'PLATFORM-ADMIN-001', name: 'Morgan Ellis', email: 'platform-admin@sitesense.demo' }

function Harness() {
  const [settings, setSettings] = useState(getDefaultPlatformSettings)
  const [draft, setDraft] = useState(getDefaultPlatformSettings)
  const [saveCount, setSaveCount] = useState(0)

  function save(next: PlatformSettings) {
    if (arePlatformSettingsEqual(settings, next)) return false
    setSettings(next)
    setSaveCount(count => count + 1)
    return true
  }

  return <>
    <output data-testid="saved-settings">{JSON.stringify(settings)}</output>
    <output data-testid="save-count">{saveCount}</output>
    <output data-testid="actor">{actor.id}</output>
    <PlatformSettingsPage settings={settings} draft={draft} onDraftChange={setDraft} onSave={save} />
  </>
}

afterEach(() => cleanup())

describe('PlatformSettings', () => {
  it('shows sensible defaults and offers each date format', () => {
    render(<Harness />)
    expect(screen.getByLabelText('Platform name')).toHaveValue('SiteSense')
    expect(screen.getByLabelText('Validity period in days (1–30)')).toHaveValue(7)
    expect(screen.getByLabelText('DD-MM-YYYY')).toBeChecked()
    expect(screen.getByLabelText('Comfortable')).toBeChecked()
    expect(screen.getByLabelText('Platform activity notifications')).toBeChecked()
    expect(screen.getByLabelText('Company request notifications')).toBeChecked()
    expect(screen.getByLabelText('Super Admin activity notifications')).toBeChecked()
    for (const format of ['DD-MM-YYYY', 'DD/MM/YYYY', 'MM/DD/YYYY', 'YYYY-MM-DD']) {
      expect(screen.getByLabelText(format)).toBeInTheDocument()
    }
  })

  it('saves a trimmed platform name and the invitation validity duration', () => {
    render(<Harness />)
    fireEvent.change(screen.getByLabelText('Platform name'), { target: { value: '  Northstar Platform  ' } })
    fireEvent.change(screen.getByLabelText('Validity period in days (1–30)'), { target: { value: '30' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(screen.getByTestId('saved-settings')).toHaveTextContent('"platformName":"Northstar Platform"')
    expect(screen.getByTestId('saved-settings')).toHaveTextContent('"companyAdminInvitationValidityDays":30')
    expect(screen.getByTestId('save-count')).toHaveTextContent('1')
  })

  it('rejects whitespace-only platform names and out-of-range or fractional validity', () => {
    render(<Harness />)
    fireEvent.change(screen.getByLabelText('Platform name'), { target: { value: '   ' } })
    fireEvent.change(screen.getByLabelText('Validity period in days (1–30)'), { target: { value: '1.5' } })
    expect(screen.getByText('Platform name is required.')).toBeInTheDocument()
    expect(screen.getByText('Invitation validity must be a whole number from 1 through 30 days.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save Changes' })).toBeDisabled()
    expect(screen.getByTestId('save-count')).toHaveTextContent('0')
  })

  it.each(['DD-MM-YYYY', 'DD/MM/YYYY', 'MM/DD/YYYY', 'YYYY-MM-DD'] as const)('saves the selected date format %s', format => {
    render(<Harness />)
    fireEvent.click(screen.getByLabelText(format))
    if (format === 'DD-MM-YYYY') {
      expect(screen.getByRole('button', { name: 'Save Changes' })).toBeDisabled()
      expect(screen.getByTestId('save-count')).toHaveTextContent('0')
      return
    }
    expect(screen.getByText(/Unsaved changes/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(screen.getByTestId('platform-settings-save-status')).toHaveTextContent('Platform settings saved.')
    expect(screen.getByTestId('saved-settings')).toHaveTextContent(`"dateFormat":"${format}"`)
    expect(screen.getByTestId('save-count')).toHaveTextContent('1')
  })

  it('edits dashboard density and notification preferences in the draft', () => {
    render(<Harness />)
    fireEvent.click(screen.getByLabelText('Compact'))
    fireEvent.click(screen.getByLabelText('Company request notifications'))
    expect(screen.getByTestId('saved-settings')).toHaveTextContent('"dashboardDensity":"Comfortable"')
    expect(screen.getByTestId('save-count')).toHaveTextContent('0')
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(screen.getByTestId('saved-settings')).toHaveTextContent('"dashboardDensity":"Compact"')
    expect(screen.getByTestId('saved-settings')).toHaveTextContent('"companyRequests":false')
    expect(screen.getByTestId('save-count')).toHaveTextContent('1')
  })

  it('does not save unchanged or cancelled draft edits', () => {
    render(<Harness />)
    expect(screen.getByRole('button', { name: 'Save Changes' })).toBeDisabled()
    fireEvent.click(screen.getByLabelText('Compact'))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel Changes' }))
    expect(screen.getByLabelText('Comfortable')).toBeChecked()
    expect(screen.getByTestId('save-count')).toHaveTextContent('0')
  })

  it('loads defaults into the draft and only saves the reset when requested', () => {
    render(<Harness />)
    fireEvent.click(screen.getByLabelText('DD/MM/YYYY'))
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    fireEvent.click(screen.getByLabelText('Compact'))
    fireEvent.click(screen.getByLabelText('Platform activity notifications'))
    fireEvent.click(screen.getByRole('button', { name: 'Reset to Defaults' }))
    expect(screen.getByTestId('platform-settings-save-status')).toHaveTextContent('Defaults loaded into the working copy')
    expect(screen.getByTestId('saved-settings')).toHaveTextContent('"dateFormat":"DD/MM/YYYY"')
    expect(screen.getByTestId('save-count')).toHaveTextContent('1')
    fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }))
    expect(screen.getByTestId('saved-settings')).toHaveTextContent('"dateFormat":"DD-MM-YYYY"')
    expect(screen.getByTestId('saved-settings')).toHaveTextContent('"platformName":"SiteSense"')
    expect(screen.getByTestId('saved-settings')).toHaveTextContent('"companyAdminInvitationValidityDays":7')
    expect(screen.getByTestId('save-count')).toHaveTextContent('2')
  })

  it('provides an unsaved-change state for navigation retention', () => {
    render(<Harness />)
    fireEvent.click(screen.getByLabelText('Compact'))
    expect(screen.getByText(/stay in this platform session while you navigate/)).toBeInTheDocument()
  })
})

