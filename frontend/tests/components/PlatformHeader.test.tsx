import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import PlatformHeader from '../../src/components/platform/PlatformHeader'
import { PLATFORM_ADMIN } from '../../src/data/platformAdmin'

afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
})

function renderPlatformHeader(overrides = {}) {
    const onLogout = vi.fn()
    const onMobileMenuToggle = vi.fn()

    render(
        <PlatformHeader
            admin={{ ...PLATFORM_ADMIN, name: 'Aastha patle', email: 'aasthapatle84@gmail.com' }}
            platformName="SiteSense"
            activePage="Dashboard"
            mobileOpen={false}
            onLogout={onLogout}
            onMobileMenuToggle={onMobileMenuToggle}
            {...overrides}
        />,
    )

    return { onLogout, onMobileMenuToggle }
}

describe('PlatformHeader', () => {
    it('renders initials circle and opens Super Admin account menu on click', () => {
        renderPlatformHeader()

        expect(screen.getByText('AP')).toBeInTheDocument()
        expect(screen.queryByText('Aastha patle')).not.toBeInTheDocument()

        const accountButton = screen.getByRole('button', { name: 'Open account menu' })
        expect(accountButton).toHaveAttribute('aria-expanded', 'false')

        fireEvent.click(accountButton)

        expect(accountButton).toHaveAttribute('aria-expanded', 'true')
        expect(screen.getByText('Aastha patle')).toBeInTheDocument()
        expect(screen.getByText('aasthapatle84@gmail.com')).toBeInTheDocument()
        expect(screen.getByText('Super Admin')).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /sign out/i })).toBeInTheDocument()
    })

    it('closes account menu on Escape and outside click', () => {
        renderPlatformHeader()

        const accountButton = screen.getByRole('button', { name: 'Open account menu' })
        fireEvent.click(accountButton)
        expect(accountButton).toHaveAttribute('aria-expanded', 'true')

        fireEvent.keyDown(window, { key: 'Escape' })
        expect(accountButton).toHaveAttribute('aria-expanded', 'false')

        fireEvent.click(accountButton)
        expect(accountButton).toHaveAttribute('aria-expanded', 'true')
        fireEvent.mouseDown(document.body)
        expect(accountButton).toHaveAttribute('aria-expanded', 'false')
    })

    it('calls onLogout when Sign out is clicked', () => {
        const { onLogout } = renderPlatformHeader()

        fireEvent.click(screen.getByRole('button', { name: 'Open account menu' }))
        fireEvent.click(screen.getByRole('button', { name: /sign out/i }))

        expect(onLogout).toHaveBeenCalledOnce()
        expect(screen.getByRole('button', { name: 'Open account menu' })).toHaveAttribute('aria-expanded', 'false')
    })
})
