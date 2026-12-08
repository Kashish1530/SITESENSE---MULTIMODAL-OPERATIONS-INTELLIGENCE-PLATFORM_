import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import AccountSetup from '../../src/components/auth/AccountSetup'
import {
  acceptInvitationApi,
  ApiException,
  getInvitationStatusApi,
} from '../../src/api/client'

vi.mock('../../src/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../src/api/client')>()
  return {
    ...actual,
    getInvitationStatusApi: vi.fn(),
    acceptInvitationApi: vi.fn(),
  }
})

const mockedStatus = vi.mocked(getInvitationStatusApi)
const mockedAccept = vi.mocked(acceptInvitationApi)

const TOKEN = 'test-invitation-token-abc123'

function setUrl(path: string) {
  window.history.replaceState({}, '', path)
}

describe('account setup invitation acceptance', () => {
  beforeEach(() => {
    setUrl(`/auth/setup?token=${TOKEN}`)
    window.localStorage.clear()
    window.sessionStorage.clear()
  })

  afterEach(() => {
    cleanup()
    setUrl('/')
  })

  it('shows an invalid-link state without calling the API when the token is missing', async () => {
    setUrl('/auth/setup')
    render(<AccountSetup />)

    expect(
      await screen.findByRole('heading', { name: 'Invitation link invalid' }),
    ).toBeInTheDocument()
    expect(mockedStatus).not.toHaveBeenCalled()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  })

  it('renders the password setup form for a pending invitation', async () => {
    mockedStatus.mockResolvedValue({ status: 'pending' })
    render(<AccountSetup />)

    expect(
      await screen.findByRole('heading', {
        name: 'Set up your company admin account',
      }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('Password')).toBeInTheDocument()
    expect(screen.getByLabelText('Confirm password')).toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Activate account' }),
    ).toBeInTheDocument()
    expect(mockedStatus).toHaveBeenCalledWith(TOKEN)
  })

  it.each([
    ['expired', 'Invitation expired'],
    ['accepted', 'Invitation already used'],
    ['revoked', 'Invitation no longer valid'],
  ])('shows the "%s" state without a password form', async (status, heading) => {
    mockedStatus.mockResolvedValue({ status })
    render(<AccountSetup />)

    expect(await screen.findByRole('heading', { name: heading })).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  })

  it('fails closed when the status lookup returns an unknown status', async () => {
    mockedStatus.mockResolvedValue({ status: 'unexpected-status' })
    render(<AccountSetup />)

    expect(
      await screen.findByRole('heading', { name: 'Invitation no longer valid' }),
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  })

  it('offers a retry when the status lookup fails', async () => {
    mockedStatus.mockRejectedValueOnce(new TypeError('network down'))
    render(<AccountSetup />)

    expect(
      await screen.findByRole('heading', { name: 'Unable to check invitation' }),
    ).toBeInTheDocument()

    mockedStatus.mockResolvedValue({ status: 'pending' })
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))

    expect(
      await screen.findByRole('heading', {
        name: 'Set up your company admin account',
      }),
    ).toBeInTheDocument()
  })

  it('validates password length before submitting', async () => {
    mockedStatus.mockResolvedValue({ status: 'pending' })
    render(<AccountSetup />)
    await screen.findByRole('heading', {
      name: 'Set up your company admin account',
    })

    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'abc' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'abc' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Activate account' }))

    expect(
      await screen.findByText('Password must be at least 6 characters.'),
    ).toBeInTheDocument()
    expect(mockedAccept).not.toHaveBeenCalled()
  })

  it('rejects a password confirmation mismatch before submitting', async () => {
    mockedStatus.mockResolvedValue({ status: 'pending' })
    render(<AccountSetup />)
    await screen.findByRole('heading', {
      name: 'Set up your company admin account',
    })

    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'DifferentPass1' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Activate account' }))

    expect(await screen.findByText('Passwords do not match.')).toBeInTheDocument()
    expect(mockedAccept).not.toHaveBeenCalled()
  })

  it('accepts the invitation, strips the token from the URL, and shows success', async () => {
    mockedStatus.mockResolvedValue({ status: 'pending' })
    mockedAccept.mockResolvedValue({
      status: 'accepted',
      user_id: 'user-1',
      email: 'jamie@northstar.demo',
    })
    render(<AccountSetup />)
    await screen.findByRole('heading', {
      name: 'Set up your company admin account',
    })

    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Activate account' }))

    expect(
      await screen.findByRole('heading', { name: 'Account activated' }),
    ).toBeInTheDocument()
    expect(screen.getByText('jamie@northstar.demo')).toBeInTheDocument()
    expect(mockedAccept).toHaveBeenCalledWith(TOKEN, 'SiteSense@2026')

    // The consumed token must not linger in the URL or browser storage.
    expect(window.location.search).toBe('')
    expect(JSON.stringify(window.localStorage)).not.toContain(TOKEN)
    expect(JSON.stringify(window.sessionStorage)).not.toContain(TOKEN)

    expect(
      screen.getByRole('link', { name: /continue to sign in/i }),
    ).toHaveAttribute('href', '/')
  })

  it('maps a 409 conflict to the already-used state', async () => {
    mockedStatus.mockResolvedValue({ status: 'pending' })
    mockedAccept.mockRejectedValue(
      new ApiException(409, 'Invitation has already been accepted.', 'CONFLICT'),
    )
    render(<AccountSetup />)
    await screen.findByRole('heading', {
      name: 'Set up your company admin account',
    })

    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Activate account' }))

    expect(
      await screen.findByRole('heading', { name: 'Invitation already used' }),
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
  })

  it('maps a 400 expired rejection to the expired state', async () => {
    mockedStatus.mockResolvedValue({ status: 'pending' })
    mockedAccept.mockRejectedValue(
      new ApiException(400, 'Invitation has expired.', 'BAD_REQUEST'),
    )
    render(<AccountSetup />)
    await screen.findByRole('heading', {
      name: 'Set up your company admin account',
    })

    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Activate account' }))

    expect(
      await screen.findByRole('heading', { name: 'Invitation expired' }),
    ).toBeInTheDocument()
  })

  it('maps a 404 rejection to the invalid-link state', async () => {
    mockedStatus.mockResolvedValue({ status: 'pending' })
    mockedAccept.mockRejectedValue(
      new ApiException(404, 'Invitation token is invalid or has been revoked.', 'NOT_FOUND'),
    )
    render(<AccountSetup />)
    await screen.findByRole('heading', {
      name: 'Set up your company admin account',
    })

    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Activate account' }))

    expect(
      await screen.findByRole('heading', { name: 'Invitation link invalid' }),
    ).toBeInTheDocument()
  })

  it('keeps the form and shows a retryable error when acceptance fails unexpectedly', async () => {
    mockedStatus.mockResolvedValue({ status: 'pending' })
    mockedAccept.mockRejectedValue(new TypeError('fetch failed'))
    render(<AccountSetup />)
    await screen.findByRole('heading', {
      name: 'Set up your company admin account',
    })

    fireEvent.change(screen.getByLabelText('Password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.change(screen.getByLabelText('Confirm password'), {
      target: { value: 'SiteSense@2026' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Activate account' }))

    expect(
      await screen.findByText(
        'We could not reach the server. Check your connection and try again.',
      ),
    ).toBeInTheDocument()
    expect(
      screen.getByRole('heading', {
        name: 'Set up your company admin account',
      }),
    ).toBeInTheDocument()
  })
})
