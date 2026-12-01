import { useEffect, useState } from 'react'
import { AlertTriangle, Camera, Eye, X } from 'lucide-react'
import { API_BASE_URL, getStoredAccessToken } from '../../api/client'
import type { ViolationSnapshot } from '../../chat/types'

function resolveAttachmentUrl(previewUrl: string): string {
    if (!previewUrl) return ''
    if (previewUrl.startsWith('http://') || previewUrl.startsWith('https://') || previewUrl.startsWith('blob:')) {
        return previewUrl
    }
    const base = API_BASE_URL.replace(/\/api\/v1\/?$/, '')
    return `${base}${previewUrl.startsWith('/') ? '' : '/'}${previewUrl}`
}

function AuthSnapshotImage({
    previewUrl,
    alt,
    className,
}: {
    previewUrl: string
    alt: string
    className?: string
}) {
    const [blobUrl, setBlobUrl] = useState<string>('')
    const [failed, setFailed] = useState(false)

    useEffect(() => {
        let active = true
        let createdUrl = ''
        const fullUrl = resolveAttachmentUrl(previewUrl)
        if (!fullUrl) {
            setFailed(true)
            return
        }

        if (fullUrl.startsWith('blob:')) {
            setBlobUrl(fullUrl)
            return
        }

        const token = getStoredAccessToken()
        fetch(fullUrl, {
            headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        })
            .then(res => {
                if (!res.ok) throw new Error(`HTTP ${res.status}`)
                return res.blob()
            })
            .then(blob => {
                if (!active) return
                createdUrl = URL.createObjectURL(blob)
                setBlobUrl(createdUrl)
            })
            .catch(() => {
                if (active) setFailed(true)
            })

        return () => {
            active = false
            if (createdUrl) URL.revokeObjectURL(createdUrl)
        }
    }, [previewUrl])

    if (failed) {
        return (
            <div className={`flex flex-col items-center justify-center bg-slate-100 text-slate-400 ${className || ''}`}>
                <Camera size={20} />
                <span className="mt-1 text-[10px]">Snapshot unavailable</span>
            </div>
        )
    }

    if (!blobUrl) {
        return (
            <div className={`animate-pulse bg-slate-200 ${className || ''}`} />
        )
    }

    return <img src={blobUrl} alt={alt} className={className} />
}

export function mapViolationSnapshots(attachmentMetadata?: any[]): ViolationSnapshot[] {
    if (!Array.isArray(attachmentMetadata)) return []
    return attachmentMetadata
        .filter(item => item && item.kind === 'violation_snapshot' && item.preview_url)
        .slice(0, 3)
        .map((item, idx) => ({
            id: item.id || `snap-${idx}`,
            name: item.name || `Snapshot ${idx + 1}`,
            previewUrl: item.preview_url,
            storagePath: item.storage_path || '',
            frameNo: item.frame_no,
            timestampSec: item.timestamp_sec,
            severity: item.severity || 'HIGH',
            zoneName: item.zone_name || 'Safety Alert',
            alertType: item.alert_type || 'violation',
            className: item.class_name || '',
        }))
}

export default function ViolationSnapshotsGallery({
    snapshots,
    compact = false,
}: {
    snapshots: ViolationSnapshot[]
    compact?: boolean
}) {
    const [zoomed, setZoomed] = useState<ViolationSnapshot | null>(null)

    if (!snapshots || snapshots.length === 0) return null

    return (
        <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50/60 p-3.5">
            <div className="mb-2.5 flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-rose-900">
                    <AlertTriangle size={14} className="text-rose-600" />
                    Top {snapshots.length} Violation &amp; Alert Snapshot{snapshots.length > 1 ? 's' : ''}
                </div>
                <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[10px] font-bold text-rose-700 border border-rose-200">
                    Saved in MinIO chat/
                </span>
            </div>

            <div className={`grid gap-2.5 ${compact ? 'grid-cols-1' : 'grid-cols-1 sm:grid-cols-3'}`}>
                {snapshots.slice(0, 3).map((snap, idx) => {
                    const isCritical = (snap.severity || '').toUpperCase() === 'CRITICAL'
                    return (
                        <button
                            key={snap.id}
                            type="button"
                            onClick={() => setZoomed(snap)}
                            className="group overflow-hidden rounded-xl border border-rose-200/80 bg-white text-left shadow-xs transition hover:border-rose-400 hover:shadow-md"
                        >
                            <div className="relative h-28 w-full overflow-hidden bg-slate-900">
                                <AuthSnapshotImage
                                    previewUrl={snap.previewUrl}
                                    alt={snap.zoneName || snap.name}
                                    className="h-full w-full object-cover transition group-hover:scale-105"
                                />
                                <span
                                    className={`absolute left-2 top-2 rounded-md px-1.5 py-0.5 text-[10px] font-bold uppercase ${
                                        isCritical
                                            ? 'bg-red-600 text-white'
                                            : 'bg-amber-500 text-slate-950'
                                    }`}
                                >
                                    #{idx + 1} · {snap.severity || 'HIGH'}
                                </span>
                                <span className="absolute bottom-2 right-2 inline-flex items-center gap-1 rounded-md bg-black/70 px-1.5 py-0.5 text-[10px] font-medium text-white">
                                    <Eye size={10} />
                                    {typeof snap.timestampSec === 'number'
                                        ? `${snap.timestampSec}s`
                                        : `Frame ${snap.frameNo ?? 0}`}
                                </span>
                            </div>
                            <div className="p-2">
                                <p className="truncate text-[11px] font-bold text-slate-900">
                                    {snap.zoneName || 'Violation Alert'}
                                </p>
                                <p className="truncate text-[10px] text-slate-500">
                                    {snap.alertType || 'alert'} · Frame {snap.frameNo ?? 0}
                                </p>
                            </div>
                        </button>
                    )
                })}
            </div>

            {zoomed && (
                <div
                    role="dialog"
                    aria-modal="true"
                    aria-label="Violation snapshot preview"
                    className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/75 p-4 backdrop-blur-xs"
                    onClick={() => setZoomed(null)}
                >
                    <div
                        className="relative max-w-3xl overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 text-white shadow-2xl"
                        onClick={e => e.stopPropagation()}
                    >
                        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
                            <div>
                                <p className="text-sm font-bold">{zoomed.zoneName || 'Violation Snapshot'}</p>
                                <p className="text-xs text-slate-400">
                                    Severity: {zoomed.severity || 'HIGH'} · Frame {zoomed.frameNo ?? 0}
                                    {typeof zoomed.timestampSec === 'number' ? ` (${zoomed.timestampSec}s)` : ''}
                                </p>
                            </div>
                            <button
                                type="button"
                                aria-label="Close snapshot preview"
                                onClick={() => setZoomed(null)}
                                className="rounded-lg p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white"
                            >
                                <X size={18} />
                            </button>
                        </div>
                        <AuthSnapshotImage
                            previewUrl={zoomed.previewUrl}
                            alt={zoomed.zoneName || zoomed.name}
                            className="max-h-[75vh] w-full object-contain bg-black"
                        />
                    </div>
                </div>
            )}
        </div>
    )
}
