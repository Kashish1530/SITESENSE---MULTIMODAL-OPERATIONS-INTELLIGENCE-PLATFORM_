import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import Login from '../../src/components/auth/Login'
import PlatformLogin from '../../src/components/auth/PlatformLogin'
import ResetPassword from '../../src/components/auth/ResetPassword'
import { INITIAL_PLATFORM_ADMINISTRATORS } from '../../src/data/platformAdmin'

afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    window.history.replaceState({}, document.title, '/')
})

describe('Forgot Password across login pages', () => {
    it('supports forgot-password flow on main Login page', async () => {
        const onLogin = vi.fn()
        const onForgotPassword = vi.fn().mockResolvedValue({
            message: 'Reset instructions sent.',
        })

        render(<Login onLogin={onLogin} onForgotPassword={onForgotPassword} error="" />)

        fireEvent.change(screen.getByLabelText('Email or Employee ID'), {
            target: { value: 'manager@example.com' },
        })
        fireEvent.click(screen.getByRole('button', { name: 'Forgot password?' }))

        const resetInput = screen.getByLabelText('Email or Employee ID') as HTMLInputElement
        expect(resetInput.value).toBe('manager@example.com')

        fireEvent.click(screen.getByRole('button', { name: 'Request password reset' }))
        await waitFor(() => {
            expect(onForgotPassword).toHaveBeenCalledWith('manager@example.com')
        })
        expect(screen.getByRole('status')).toHaveTextContent('Reset instructions sent.')

        fireEvent.click(screen.getByRole('button', { name: 'Back to sign in' }))
        expect(screen.getByRole('button', { name: /sign in/i })).toBeInTheDocument()
    })

    it('supports forgot-password flow on Super Admin PlatformLogin page', async () => {
        const onLogin = vi.fn()
        const onForgotPassword = vi.fn().mockResolvedValue({
            message: 'Super Admin reset link sent.',
        })

        render(
            <PlatformLogin
                platformName="SiteSense"
                administrators={INITIAL_PLATFORM_ADMINISTRATORS}
                isSynced
                onLogin={onLogin}
                onForgotPassword={onForgotPassword}
            />,
        )

        fireEvent.change(screen.getByLabelText('Platform admin email'), {
            target: { value: 'super@example.com' },
        })
        fireEvent.click(screen.getByRole('button', { name: 'Forgot password?' }))

        const resetInput = screen.getByLabelText('Reset platform admin email') as HTMLInputElement
        expect(resetInput.value).toBe('super@example.com')

        fireEvent.click(screen.getByRole('button', { name: 'Send reset link' }))
        await waitFor(() => {
            expect(onForgotPassword).toHaveBeenCalledWith('super@example.com')
        })
        expect(screen.getByRole('status')).toHaveTextContent('Super Admin reset link sent.')

        fireEvent.click(screen.getByRole('button', { name: 'Back to sign in' }))
        expect(screen.getByRole('button', { name: 'Platform Login' })).toBeInTheDocument()
    })

    it('fails closed on ResetPassword when token is missing', () => {
        window.history.replaceState({}, document.title, '/auth/reset-password')
        render(<ResetPassword />)
        expect(screen.getByRole('heading', { name: 'Invalid reset link' })).toBeInTheDocument()
        expect(screen.queryByLabelText('New password')).not.toBeInTheDocument()
    })
})
