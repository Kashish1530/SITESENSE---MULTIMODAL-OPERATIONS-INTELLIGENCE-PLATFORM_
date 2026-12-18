import { afterEach, describe, expect, it, vi } from 'vitest'
import {
    cleanup,
    fireEvent,
    render,
    screen,
    waitFor,
} from '@testing-library/react'

import SitesZonesPage from '../../src/components/zones/SitesZonesPage'
import * as apiClient from '../../src/api/client'
import { DEMO_SITES, DEMO_USERS } from '../../src/data/users'

const admin = DEMO_USERS.find(user => user.id === 'USER-001')!
const northSupervisor = DEMO_USERS.find(user => user.id === 'USER-002')!

afterEach(() => {
    localStorage.clear()
    sessionStorage.clear()
    cleanup()
    vi.restoreAllMocks()
})

describe('SitesZonesPage (Sites-only management view)', () => {
    it('shows all sites and Add Site button to an admin without zone/camera configuration UI', () => {
        render(<SitesZonesPage currentUser={admin} />)

        expect(screen.getByRole('heading', { name: 'All Sites' })).toBeInTheDocument()
        expect(screen.getByRole('button', { name: /Add Site/i })).toBeInTheDocument()
        for (const site of DEMO_SITES) {
            expect(screen.getByText(site.name)).toBeInTheDocument()
        }

        // Zone & camera configuration controls are removed
        expect(screen.queryByRole('combobox', { name: 'Camera' })).not.toBeInTheDocument()
        expect(screen.queryByRole('button', { name: /Add camera/i })).not.toBeInTheDocument()
        expect(screen.queryByRole('button', { name: /Edit configuration/i })).not.toBeInTheDocument()
        expect(screen.queryByText(/Detection classes/i)).not.toBeInTheDocument()
        expect(screen.queryByText(/Background & Zone Drawing/i)).not.toBeInTheDocument()
    })

    it('limits a supervisor to their assigned site and hides Add Site', () => {
        render(<SitesZonesPage currentUser={northSupervisor} />)

        expect(screen.getByText(DEMO_SITES[0].name)).toBeInTheDocument()
        for (const other of DEMO_SITES.slice(1)) {
            expect(screen.queryByText(other.name)).not.toBeInTheDocument()
        }
        expect(screen.queryByRole('button', { name: /Add Site/i })).not.toBeInTheDocument()
        expect(screen.getByText('Supervisor · View only')).toBeInTheDocument()
    })

    it('filters sites by search query and resets via Clear filters', () => {
        render(<SitesZonesPage currentUser={admin} />)

        const searchInput = screen.getByLabelText('Search sites')
        fireEvent.change(searchInput, { target: { value: DEMO_SITES[1].name } })

        expect(screen.getByText(DEMO_SITES[1].name)).toBeInTheDocument()
        expect(screen.queryByText(DEMO_SITES[0].name)).not.toBeInTheDocument()

        fireEvent.change(searchInput, { target: { value: 'nonexistent-site-xyz' } })
        expect(screen.getByText('No sites match your filters')).toBeInTheDocument()

        fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
        expect(screen.getByText(DEMO_SITES[0].name)).toBeInTheDocument()
        expect(screen.getByText(DEMO_SITES[1].name)).toBeInTheDocument()
    })

    it('opens Add Site modal when admin clicks Add Site', () => {
        render(<SitesZonesPage currentUser={admin} />)

        fireEvent.click(screen.getByRole('button', { name: /Add Site/i }))
        expect(screen.getByRole('heading', { name: /Add New Site/i })).toBeInTheDocument()
    })

    it('loads live sites from backend and lets admin update site supervisor', async () => {
        vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
        vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([
            {
                id: '11111111-1111-1111-1111-111111111111',
                name: 'Heaven Hill',
                region: 'West',
                type: 'construction',
                location: 'Pune',
                supervisorName: 'Meera Nyar',
                active: true,
            },
            {
                id: '22222222-2222-2222-2222-222222222222',
                name: 'Urban Rise',
                region: 'West',
                type: 'warehouse',
                location: 'Mumbai',
                supervisorName: null,
                active: true,
            },
        ] as any)
        vi.spyOn(apiClient, 'getUsersDirectoryApi').mockResolvedValue([
            {
                id: 'u-mgr-1',
                name: 'Meera Nyar',
                email: 'meera@sitesense.io',
                role: 'manager',
                is_active: true,
            },
            {
                id: 'u-mgr-2',
                name: 'Aastha Patle',
                email: 'aastha@sitesense.io',
                role: 'manager',
                is_active: true,
            },
        ] as any)
        const updateSpy = vi.spyOn(apiClient, 'updateSiteApi').mockResolvedValue({
            id: '22222222-2222-2222-2222-222222222222',
            name: 'Urban Rise',
            region: 'West',
            type: 'warehouse',
            location: 'Mumbai',
            supervisorName: 'Aastha Patle',
            active: true,
        } as any)

        render(<SitesZonesPage currentUser={admin} />)

        expect(await screen.findByText('Heaven Hill')).toBeInTheDocument()
        expect(screen.getByText('Urban Rise')).toBeInTheDocument()

        const supSelect = await screen.findByLabelText('Site Supervisor for Urban Rise')
        fireEvent.change(supSelect, { target: { value: 'Aastha Patle' } })

        await waitFor(() => {
            expect(updateSpy).toHaveBeenCalledWith(
                '22222222-2222-2222-2222-222222222222',
                { supervisor_name: 'Aastha Patle' },
            )
        })
        expect(
            await screen.findByText(/Site supervisor updated to Aastha Patle/i),
        ).toBeInTheDocument()
    })
})
