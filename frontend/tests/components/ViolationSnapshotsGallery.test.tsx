import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import ViolationSnapshotsGallery, {
    mapViolationSnapshots,
} from '../../src/components/chat/ViolationSnapshotsGallery'

afterEach(cleanup)

describe('ViolationSnapshotsGallery', () => {
    it('maps at most top 3 violation_snapshot items from attachment_metadata', () => {
        const mapped = mapViolationSnapshots([
            { kind: 'ticket', ticket_id: 't1' },
            {
                kind: 'violation_snapshot',
                id: 's1',
                name: 'f65_5.jpg',
                preview_url: '/api/v1/chat/attachments/s1?path=chat/sess/ev_1/f65_5.jpg',
                storage_path: 'chat/sess/ev_1/f65_5.jpg',
                frame_no: 65,
                timestamp_sec: 2.7,
                severity: 'CRITICAL',
                zone_name: 'Dynamic Danger Zone (Forklift #26)',
                alert_type: 'machinery_proximity',
            },
            {
                kind: 'violation_snapshot',
                id: 's2',
                name: 'f0_1.jpg',
                preview_url: '/api/v1/chat/attachments/s2?path=chat/sess/ev_1/f0_1.jpg',
                storage_path: 'chat/sess/ev_1/f0_1.jpg',
                frame_no: 0,
                timestamp_sec: 0.0,
                severity: 'HIGH',
                zone_name: 'PPE Compliance (Missing Helmet)',
                alert_type: 'ppe_missing_helmet',
            },
            {
                kind: 'violation_snapshot',
                id: 's3',
                name: 'f5_2.jpg',
                preview_url: '/api/v1/chat/attachments/s3?path=chat/sess/ev_1/f5_2.jpg',
                storage_path: 'chat/sess/ev_1/f5_2.jpg',
                frame_no: 5,
                timestamp_sec: 0.2,
                severity: 'HIGH',
                zone_name: 'PPE Compliance (Missing Vest)',
                alert_type: 'ppe_missing_vest',
            },
            {
                kind: 'violation_snapshot',
                id: 's4',
                name: 'f40_3.jpg',
                preview_url: '/api/v1/chat/attachments/s4?path=chat/sess/ev_1/f40_3.jpg',
                storage_path: 'chat/sess/ev_1/f40_3.jpg',
                frame_no: 40,
                timestamp_sec: 1.6,
                severity: 'HIGH',
                zone_name: 'Extra Alert',
                alert_type: 'ppe_missing_vest',
            },
        ])

        expect(mapped).toHaveLength(3)
        expect(mapped[0].severity).toBe('CRITICAL')
        expect(mapped[0].frameNo).toBe(65)
    })

    it('renders the top 3 violation snapshot cards inside AI response', () => {
        const snapshots = mapViolationSnapshots([
            {
                kind: 'violation_snapshot',
                id: 's1',
                name: 'f65_5.jpg',
                preview_url: 'blob:http://localhost/snap1',
                storage_path: 'chat/sess/ev_1/f65_5.jpg',
                frame_no: 65,
                timestamp_sec: 2.7,
                severity: 'CRITICAL',
                zone_name: 'Dynamic Danger Zone (Forklift #26)',
                alert_type: 'machinery_proximity',
            },
            {
                kind: 'violation_snapshot',
                id: 's2',
                name: 'f0_1.jpg',
                preview_url: 'blob:http://localhost/snap2',
                storage_path: 'chat/sess/ev_1/f0_1.jpg',
                frame_no: 0,
                timestamp_sec: 0.0,
                severity: 'HIGH',
                zone_name: 'PPE Compliance (Missing Helmet)',
                alert_type: 'ppe_missing_helmet',
            },
        ])

        render(<ViolationSnapshotsGallery snapshots={snapshots} />)

        expect(screen.getByText(/Top 2 Violation & Alert Snapshots/i)).toBeInTheDocument()
        expect(screen.getByText('Dynamic Danger Zone (Forklift #26)')).toBeInTheDocument()
        expect(screen.getByText('PPE Compliance (Missing Helmet)')).toBeInTheDocument()
        expect(screen.getByText(/#1 · CRITICAL/)).toBeInTheDocument()
        expect(screen.getByText(/#2 · HIGH/)).toBeInTheDocument()
    })
})
