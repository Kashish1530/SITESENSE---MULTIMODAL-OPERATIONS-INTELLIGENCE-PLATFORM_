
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
import { DEMO_USERS } from '../../src/data/users'

const admin = DEMO_USERS.find(user => user.id === 'USER-001')!
const northSupervisor = DEMO_USERS.find(user => user.id === 'USER-002')!

afterEach(() => {
    localStorage.clear()
    sessionStorage.clear()
    cleanup()
    vi.restoreAllMocks()
})

describe('SitesZonesPage', () => {
    describe('site access', () => {
        it('shows all sites to an admin', () => {
            render(<SitesZonesPage currentUser={admin} />)

            const siteSelect = screen.getByRole('combobox', {
                name: 'Site',
            }) as HTMLSelectElement

            expect(siteSelect.options).toHaveLength(3)
            expect(siteSelect).toHaveValue('SITE-001')
            expect(screen.getByRole('button', {
                name: 'Edit configuration',
            })).toBeInTheDocument()
        })

        it('limits a supervisor to their assigned site', () => {
            render(<SitesZonesPage currentUser={northSupervisor} />)

            const siteSelect = screen.getByRole('combobox', {
                name: 'Site',
            }) as HTMLSelectElement

            expect(siteSelect.options).toHaveLength(1)
            expect(siteSelect).toHaveValue('SITE-001')
            expect(siteSelect.options[0].text).toBe('North Warehouse')

            expect(screen.queryByRole('button', {
                name: 'Edit configuration',
            })).not.toBeInTheDocument()

            expect(screen.getAllByRole('checkbox').every(
                checkbox => (checkbox as HTMLInputElement).disabled,
            )).toBe(true)
        })
    })

    describe('editing behavior', () => {
        it('does not enter edit mode when switching cameras', () => {
            render(<SitesZonesPage currentUser={admin} />)

            const cameraSelect = screen.getByRole('combobox', {
                name: 'Camera',
            }) as HTMLSelectElement

            expect(screen.getAllByRole('checkbox').every(
                checkbox => (checkbox as HTMLInputElement).disabled,
            )).toBe(true)

            fireEvent.change(cameraSelect, {
                target: { value: 'SITE-001-CAM-02' },
            })

            expect(cameraSelect).toHaveValue('SITE-001-CAM-02')
            expect(screen.getByRole('button', {
                name: 'Edit configuration',
            })).toBeInTheDocument()

            expect(screen.getAllByRole('checkbox').every(
                checkbox => (checkbox as HTMLInputElement).disabled,
            )).toBe(true)
        })

        it('allows class changes only after explicitly entering edit mode', () => {
            render(<SitesZonesPage currentUser={admin} />)

            const firstCheckbox = screen.getAllByRole('checkbox')[0]

            expect(firstCheckbox).toBeDisabled()

            fireEvent.click(screen.getByRole('button', {
                name: 'Edit configuration',
            }))

            expect(firstCheckbox).toBeEnabled()
        })

        it('saves changes and Discard restores the last saved state', async () => {
            vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
            vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([])
            vi.spyOn(apiClient, 'getZonesApi').mockResolvedValue({ zones: [], lines: [] } as any)
            vi.spyOn(apiClient, 'saveZoneApi').mockResolvedValue({ id: '22222222-2222-2222-2222-222222222222' } as any)
            vi.spyOn(apiClient, 'updateZoneApi').mockResolvedValue({ id: '33333333-3333-3333-3333-333333333333' } as any)
            vi.spyOn(apiClient, 'deleteZoneApi').mockResolvedValue({} as any)

            render(<SitesZonesPage currentUser={admin} />)

            fireEvent.click(screen.getByRole('button', {
                name: 'Edit configuration',
            }))

            const firstCheckbox = screen.getAllByRole('checkbox')[0]

            fireEvent.click(firstCheckbox)

            expect(firstCheckbox).toBeChecked()
            expect(screen.getByText(/Unsaved changes/)).toBeInTheDocument()

            const saveButton = screen.getByRole('button', {
                name: 'Save changes',
            })

            expect(saveButton).toBeEnabled()
            fireEvent.click(saveButton)

            expect(await screen.findByRole('button', {
                name: 'Edit configuration',
            })).toBeInTheDocument()

            expect(screen.getAllByRole('checkbox')[0]).toBeChecked()
            expect(screen.getAllByRole('checkbox').every(
                checkbox => (checkbox as HTMLInputElement).disabled,
            )).toBe(true)

            fireEvent.click(screen.getByRole('button', {
                name: 'Edit configuration',
            }))

            fireEvent.click(screen.getAllByRole('checkbox')[0])

            expect(screen.getAllByRole('checkbox')[0]).not.toBeChecked()

            fireEvent.click(screen.getByRole('button', {
                name: 'Discard',
            }))

            expect(screen.getAllByRole('checkbox')[0]).toBeChecked()
            expect(screen.getByRole('button', {
                name: 'Edit configuration',
            })).toBeInTheDocument()
        })
    })

    describe('unsaved changes protection', () => {
        it('keeps the current camera when the user cancels switching', () => {
            const confirmSpy = vi.spyOn(window, 'confirm')
                .mockReturnValue(false)

            render(<SitesZonesPage currentUser={admin} />)

            fireEvent.click(screen.getByRole('button', {
                name: 'Edit configuration',
            }))

            fireEvent.click(screen.getAllByRole('checkbox')[0])

            const cameraSelect = screen.getByRole('combobox', {
                name: 'Camera',
            }) as HTMLSelectElement

            fireEvent.change(cameraSelect, {
                target: { value: 'SITE-001-CAM-02' },
            })

            expect(confirmSpy).toHaveBeenCalledOnce()
            expect(cameraSelect).toHaveValue('SITE-001-CAM-01')
            expect(screen.getByText(/Unsaved changes/)).toBeInTheDocument()
        })

        it('discards unsaved changes and switches when the user confirms', () => {
            vi.spyOn(window, 'confirm').mockReturnValue(true)

            render(<SitesZonesPage currentUser={admin} />)

            fireEvent.click(screen.getByRole('button', {
                name: 'Edit configuration',
            }))

            fireEvent.click(screen.getAllByRole('checkbox')[0])

            const cameraSelect = screen.getByRole('combobox', {
                name: 'Camera',
            }) as HTMLSelectElement

            fireEvent.change(cameraSelect, {
                target: { value: 'SITE-001-CAM-02' },
            })

            expect(cameraSelect).toHaveValue('SITE-001-CAM-02')
            expect(screen.queryByText(/Unsaved changes/)).not.toBeInTheDocument()

            expect(screen.getByRole('button', {
                name: 'Edit configuration',
            })).toBeInTheDocument()

            expect(screen.getAllByRole('checkbox').every(
                checkbox => (checkbox as HTMLInputElement).disabled,
            )).toBe(true)
        })
    })

    describe('backend persistence', () => {
        it('allows admin to add a camera, draw a zone on a frame, and persist via /zones API', async () => {
            vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue('fake-jwt-token')
            vi.spyOn(apiClient, 'getSitesApi').mockResolvedValue([
                {
                    id: '11111111-1111-1111-1111-111111111111',
                    name: 'Plant Delta',
                    region: 'West',
                    type: 'warehouse',
                    location: 'Bay 9',
                    active: true,
                },
            ])
            vi.spyOn(apiClient, 'getZonesApi').mockResolvedValue({
                site_id: '11111111-1111-1111-1111-111111111111',
                zones: [],
                lines: [],
            })
            const uploadBgSpy = vi.spyOn(apiClient, 'uploadChatAttachmentApi').mockResolvedValue({
                id: 'att-bg-1',
                name: 'cam03.png',
                type: 'image',
                mime_type: 'image/png',
                size: 128,
                path: 'chat/general/cam03.png',
                download_url: '/api/v1/chat/attachments/att-bg-1',
            } as any)
            const saveZoneSpy = vi.spyOn(apiClient, 'saveZoneApi').mockResolvedValue({
                id: '22222222-2222-2222-2222-222222222222',
                site_id: '11111111-1111-1111-1111-111111111111',
                camera_id: '11111111-1111-1111-1111-111111111111-dock-cam-03',
                name: 'Forklift Exclusion Zone',
                zone_type: 'polygon',
                coordinates: [[10, 10], [80, 10], [40, 80]],
                applicable_classes: ['forklift'],
                is_active: true,
            })

            const { container } = render(<SitesZonesPage currentUser={admin} />)

            await waitFor(() => {
                expect(screen.getByRole('combobox', { name: 'Site' })).toHaveValue(
                    '11111111-1111-1111-1111-111111111111',
                )
            })

            // Add new camera
            fireEvent.click(screen.getByRole('button', { name: 'Add camera' }))
            fireEvent.change(screen.getByLabelText('New camera name'), {
                target: { value: 'Dock Cam 03' },
            })
            fireEvent.click(screen.getByRole('button', { name: 'Create' }))

            // Enter edit mode
            fireEvent.click(screen.getByRole('button', { name: 'Edit configuration' }))

            // Upload an image background via FileReader mock
            const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement
            const originalFileReader = window.FileReader
            class MockFileReader {
                result = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
                onload: ((this: FileReader, ev: ProgressEvent<FileReader>) => any) | null = null
                readAsDataURL() {
                    this.onload?.call(this as unknown as FileReader, {} as ProgressEvent<FileReader>)
                }
            }
            window.FileReader = MockFileReader as unknown as typeof FileReader
            const fakeFile = new File(['img'], 'cam03.png', { type: 'image/png' })
            fireEvent.change(fileInput, { target: { files: [fakeFile] } })
            window.FileReader = originalFileReader

            await waitFor(() => {
                expect(screen.getByRole('button', { name: 'Add Zone' })).toBeInTheDocument()
            })

            // Draw polygon zone
            fireEvent.click(screen.getByRole('button', { name: 'Add Zone' }))
            const overlay = container.querySelector('svg[aria-label="Zone drawing overlay"]') as SVGSVGElement
            Object.defineProperty(overlay, 'getBoundingClientRect', {
                configurable: true,
                value: () => ({ left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 }),
            })
            fireEvent.click(overlay, { clientX: 10, clientY: 10 })
            fireEvent.click(overlay, { clientX: 80, clientY: 10 })
            fireEvent.click(overlay, { clientX: 40, clientY: 80 })

            fireEvent.change(screen.getByPlaceholderText(/Loading Bay/i), {
                target: { value: 'Forklift Exclusion Zone' },
            })
            const forkliftCheckboxes = screen.getAllByLabelText(/Forklift/i)
            fireEvent.click(forkliftCheckboxes[forkliftCheckboxes.length - 1])
            fireEvent.click(screen.getByRole('button', { name: 'Finish Zone' }))

            // Save configuration -> should call POST /zones
            fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))

            await waitFor(() => {
                expect(saveZoneSpy).toHaveBeenCalledTimes(1)
            })
            expect(saveZoneSpy).toHaveBeenCalledWith(
                expect.objectContaining({
                    site_id: '11111111-1111-1111-1111-111111111111',
                    camera_id: '11111111-1111-1111-1111-111111111111-dock-cam-03',
                    name: 'Forklift Exclusion Zone',
                    zone_type: 'polygon',
                    coordinates: [[10, 10], [80, 10], [40, 80]],
                    applicable_classes: ['forklift'],
                    rules_config: expect.objectContaining({
                        coordinate_space: 'normalized_100',
                        clear_required: true,
                        background: expect.objectContaining({
                            id: 'att-bg-1',
                            download_url: '/api/v1/chat/attachments/att-bg-1',
                        }),
                    }),
                }),
            )
            expect(
                await screen.findByText(
                    'Configuration saved and active in the detection pipeline.',
                ),
            ).toBeInTheDocument()
            // Background frame was uploaded to server storage on save
            expect(uploadBgSpy).toHaveBeenCalledWith(expect.any(File))
        })

        it('requires authentication to save instead of silently keeping a local-only copy', async () => {
            vi.spyOn(apiClient, 'getStoredAccessToken').mockReturnValue(null)
            const saveZoneSpy = vi.spyOn(apiClient, 'saveZoneApi')

            const { container } = render(<SitesZonesPage currentUser={admin} />)

            fireEvent.click(screen.getByRole('button', { name: 'Edit configuration' }))

            const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement
            const originalFileReader = window.FileReader
            class MockFileReader {
                result = 'data:image/png;base64,iVBORw0KGgo='
                onload: ((this: FileReader, ev: ProgressEvent<FileReader>) => any) | null = null
                readAsDataURL() {
                    this.onload?.call(this as unknown as FileReader, {} as ProgressEvent<FileReader>)
                }
            }
            window.FileReader = MockFileReader as unknown as typeof FileReader
            fireEvent.change(fileInput, {
                target: { files: [new File(['img'], 'frame.png', { type: 'image/png' })] },
            })
            window.FileReader = originalFileReader

            fireEvent.click(await screen.findByRole('button', { name: 'Save changes' }))

            expect(
                await screen.findByText(/Authentication required to save zone configuration/i),
            ).toBeInTheDocument()
            expect(saveZoneSpy).not.toHaveBeenCalled()
        })
    })
})
