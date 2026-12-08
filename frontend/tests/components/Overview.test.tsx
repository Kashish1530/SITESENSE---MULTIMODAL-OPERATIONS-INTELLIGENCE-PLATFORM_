import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import Overview from '../../src/components/dashboard/Overview'

beforeEach(() => {
    sessionStorage.clear()
    localStorage.clear()
})

afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    sessionStorage.clear()
    localStorage.clear()
})

describe('Overview Management Dashboard (Feature 6.7)', () => {
    it('loads live DB metrics from /admin/dashboard and applies site/date filters', async () => {
        sessionStorage.setItem('sitesense_access_token', 'mock-jwt-token')

        const sitesPayload = [
            { id: 'site-1', name: 'North Hub', type: 'warehouse', location: 'Zone A' },
            { id: 'site-2', name: 'South Plant', type: 'manufacturing', location: 'Bay B' },
        ]

        const allDashboardPayload = {
            total: 12,
            completed: 10,
            passed: 7,
            failed: 3,
            pass_rate: 70.0,
            failure_rate: 30.0,
            total_findings: 14,
            passed_findings: 10,
            failed_findings: 4,
            pending_reviews: 2,
            overdue: 1,
            trend: [
                { month: '2026-10', label: 'Oct 2026', created: 5, completed: 4 },
                { month: '2026-11', label: 'Nov 2026', created: 7, completed: 6 },
            ],
            failed_rules: [
                { rule_id: 'r-1', rule_name: 'Helmet Mandatory', policy_ref: 'WHP-003', severity: 'high', count: 3 },
                { rule_id: 'r-2', rule_name: 'Walkway Clearance', policy_ref: 'WHP-004', severity: 'medium', count: 1 },
            ],
            site_risks: [
                {
                    site_id: 'site-1',
                    site_name: 'North Hub',
                    total_inspections: 7,
                    failed_inspections: 2,
                    failed_findings: 3,
                    overdue_inspections: 1,
                    pending_reviews: 2,
                    score: 16,
                },
                {
                    site_id: 'site-2',
                    site_name: 'South Plant',
                    total_inspections: 5,
                    failed_inspections: 1,
                    failed_findings: 1,
                    overdue_inspections: 0,
                    pending_reviews: 0,
                    score: 5,
                },
            ],
            pending_review_items: [
                {
                    id: 'ext-1',
                    item_type: 'extraction',
                    title: 'Document Extraction: permit_id',
                    site_id: 'site-1',
                    site_name: 'North Hub',
                    confidence_score: 0.58,
                    flagged_reason: 'Low confidence OCR extraction',
                    created_at: '2026-11-15T10:00:00Z',
                },
            ],
        }

        const filteredPayload = {
            ...allDashboardPayload,
            total: 5,
            completed: 5,
            passed: 5,
            failed: 0,
            pass_rate: 100.0,
            failure_rate: 0.0,
            pending_reviews: 0,
            overdue: 0,
            failed_rules: [],
            site_risks: [allDashboardPayload.site_risks[1]],
            pending_review_items: [],
        }

        const seenUrls: string[] = []
        vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
            const url = String(input)
            seenUrls.push(url)
            if (url.includes('/sites')) {
                return new Response(JSON.stringify({ items: sitesPayload }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.includes('/admin/dashboard')) {
                const payload = url.includes('site_id=site-2') ? filteredPayload : allDashboardPayload
                return new Response(JSON.stringify(payload), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            return new Response(JSON.stringify({}), { status: 404 })
        })

        render(<Overview inspections={[]} />)

        expect(await screen.findByText('Helmet Mandatory (WHP-003)')).toBeInTheDocument()
        expect(screen.getByText('70%')).toBeInTheDocument()
        expect(screen.getByText('30%')).toBeInTheDocument()
        expect(screen.getByText('Risk score: 16')).toBeInTheDocument()
        expect(screen.getByText('Document Extraction: permit_id')).toBeInTheDocument()
        expect(screen.getByText(/Low-Conf Extraction \(58%\)/)).toBeInTheDocument()

        const siteSelect = await screen.findByLabelText(/^site$/i)
        fireEvent.change(siteSelect, { target: { value: 'site-2' } })

        await waitFor(() => {
            expect(seenUrls.some(u => u.includes('/admin/dashboard?site_id=site-2'))).toBe(true)
            expect(screen.getByText('100%')).toBeInTheDocument()
        })
    })
})
