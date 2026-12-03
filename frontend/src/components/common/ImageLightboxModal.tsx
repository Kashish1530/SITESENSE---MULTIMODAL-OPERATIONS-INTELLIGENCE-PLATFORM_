import { useEffect, useMemo, useState } from 'react'
import {
    ChevronLeft,
    ChevronRight,
    Download,
    ExternalLink,
    FileSpreadsheet,
    FileText,
    Film,
    X,
} from 'lucide-react'
import { API_BASE_URL, getStoredAccessToken } from '../../api/client'

export type LightboxMediaType = 'image' | 'video' | 'pdf' | 'excel' | 'doc'

export interface LightboxImage {
    url: string
    name: string
    subtitle?: string
    mediaType?: LightboxMediaType
}

interface ImageLightboxModalProps {
    images: LightboxImage[]
    currentIndex: number
    isOpen: boolean
    onClose: () => void
    onChangeIndex: (index: number) => void
}

function resolveMediaUrl(rawUrl: string): string {
    if (!rawUrl) return ''
    if (
        rawUrl.startsWith('http://') ||
        rawUrl.startsWith('https://') ||
        rawUrl.startsWith('blob:') ||
        rawUrl.startsWith('data:')
    ) {
        return rawUrl
    }
    const base = API_BASE_URL.replace(/\/api\/v1\/?$/, '')
    return `${base}${rawUrl.startsWith('/') ? '' : '/'}${rawUrl}`
}

export function inferLightboxMediaType(item: Pick<LightboxImage, 'name' | 'mediaType'>): LightboxMediaType {
    if (item.mediaType) return item.mediaType
    const lower = (item.name || '').toLowerCase()
    if (/\.(mp4|mov|avi|webm|mkv)$/i.test(lower)) return 'video'
    if (lower.endsWith('.pdf')) return 'pdf'
    if (/\.(xlsx|xls|csv)$/i.test(lower)) return 'excel'
    if (/\.(doc|docx|txt|md|json)$/i.test(lower)) return 'doc'
    return 'image'
}

function useResolvedMediaUrl(rawUrl: string): string {
    const [resolvedUrl, setResolvedUrl] = useState<string>(rawUrl)

    useEffect(() => {
        if (!rawUrl || rawUrl.startsWith('blob:') || rawUrl.startsWith('data:')) {
            setResolvedUrl(rawUrl)
            return
        }

        let active = true
        let createdBlobUrl = ''
        const fullUrl = resolveMediaUrl(rawUrl)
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
                createdBlobUrl = URL.createObjectURL(blob)
                setResolvedUrl(createdBlobUrl)
            })
            .catch(() => {
                if (active) setResolvedUrl(fullUrl)
            })

        return () => {
            active = false
            if (createdBlobUrl) URL.revokeObjectURL(createdBlobUrl)
        }
    }, [rawUrl])

    return resolvedUrl
}

function parseCsvRows(csvText: string): string[][] {
    return csvText
        .split(/\r?\n/)
        .filter(line => line.trim().length > 0)
        .slice(0, 100)
        .map(line => line.split(',').map(cell => cell.replace(/^"|"$/g, '').trim()))
}

function LightboxThumbnail({ item }: { item: LightboxImage }) {
    const mediaType = inferLightboxMediaType(item)
    const resolvedUrl = useResolvedMediaUrl(mediaType === 'image' ? item.url : '')

    if (mediaType === 'video') {
        return (
            <div className="flex h-full w-full flex-col items-center justify-center bg-slate-800 text-blue-300">
                <Film size={18} />
                <span className="mt-0.5 text-[8px] font-bold uppercase">VID</span>
            </div>
        )
    }

    if (mediaType === 'pdf') {
        return (
            <div className="flex h-full w-full flex-col items-center justify-center bg-red-950/70 text-red-300">
                <FileText size={18} />
                <span className="mt-0.5 text-[8px] font-bold uppercase">PDF</span>
            </div>
        )
    }

    if (mediaType === 'excel') {
        return (
            <div className="flex h-full w-full flex-col items-center justify-center bg-emerald-950/70 text-emerald-300">
                <FileSpreadsheet size={18} />
                <span className="mt-0.5 text-[8px] font-bold uppercase">XLS</span>
            </div>
        )
    }

    if (mediaType === 'doc') {
        return (
            <div className="flex h-full w-full flex-col items-center justify-center bg-slate-800 text-slate-200">
                <FileText size={18} />
                <span className="mt-0.5 text-[8px] font-bold uppercase">DOC</span>
            </div>
        )
    }

    return <img src={resolvedUrl} alt={item.name} className="h-full w-full object-cover" />
}

function LightboxStageContent({
    item,
    resolvedUrl,
}: {
    item: LightboxImage
    resolvedUrl: string
}) {
    const mediaType = inferLightboxMediaType(item)
    const lowerName = (item.name || '').toLowerCase()
    const isTextReadable =
        lowerName.endsWith('.csv') ||
        lowerName.endsWith('.txt') ||
        lowerName.endsWith('.md') ||
        lowerName.endsWith('.json')

    const [textPreview, setTextPreview] = useState<string | null>(null)

    useEffect(() => {
        if (!isTextReadable || !resolvedUrl) {
            setTextPreview(null)
            return
        }

        let active = true
        fetch(resolvedUrl)
            .then(res => (res.ok ? res.text() : Promise.reject(new Error(`HTTP ${res.status}`))))
            .then(txt => {
                if (active) setTextPreview(txt.slice(0, 50000))
            })
            .catch(() => {
                if (active) setTextPreview(null)
            })

        return () => {
            active = false
        }
    }, [isTextReadable, resolvedUrl])

    const csvRows = useMemo(() => {
        if (!lowerName.endsWith('.csv') || !textPreview) return []
        return parseCsvRows(textPreview)
    }, [lowerName, textPreview])

    if (!resolvedUrl) {
        return (
            <div className="flex h-full w-full flex-col items-center justify-center gap-3 text-center text-slate-300 p-6">
                <FileText size={48} className="text-slate-400" />
                <p className="text-base font-semibold text-white">{item.name}</p>
                <p className="text-xs text-slate-400">Preview URL is not available for this record.</p>
            </div>
        )
    }

    if (mediaType === 'video') {
        return (
            <video
                key={resolvedUrl}
                src={resolvedUrl}
                controls
                autoPlay
                playsInline
                aria-label={`Video player for ${item.name}`}
                className="h-full w-full rounded bg-black object-contain"
            />
        )
    }

    if (mediaType === 'pdf') {
        return (
            <iframe
                key={resolvedUrl}
                src={resolvedUrl}
                title={`PDF preview of ${item.name}`}
                className="h-full w-full rounded border-0 bg-white"
            />
        )
    }

    if (lowerName.endsWith('.csv') && csvRows.length > 0) {
        return (
            <div className="h-full w-full overflow-auto rounded-lg border border-slate-700 bg-white text-slate-900">
                <table className="w-full border-collapse text-left text-xs">
                    <thead className="sticky top-0 bg-slate-100 text-slate-700">
                        <tr>
                            {csvRows[0].map((header, idx) => (
                                <th key={idx} className="border-b border-slate-200 px-3 py-2 font-bold">
                                    {header || `Column ${idx + 1}`}
                                </th>
                            ))}
                        </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                        {csvRows.slice(1).map((row, rIdx) => (
                            <tr key={rIdx} className="hover:bg-slate-50">
                                {row.map((cell, cIdx) => (
                                    <td key={cIdx} className="px-3 py-1.5 text-slate-700">
                                        {cell}
                                    </td>
                                ))}
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
        )
    }

    if (isTextReadable && textPreview !== null) {
        return (
            <div className="h-full w-full overflow-auto rounded-lg border border-slate-700 bg-slate-950 p-5 text-left">
                <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed text-slate-100">
                    {textPreview}
                </pre>
            </div>
        )
    }

    if (mediaType === 'excel' || mediaType === 'doc') {
        const isExcel = mediaType === 'excel'
        return (
            <div className="flex h-full w-full flex-col items-center justify-center gap-4 rounded-xl border border-slate-800 bg-slate-950/80 p-8 text-center">
                <div
                    className={`flex h-20 w-20 items-center justify-center rounded-2xl ${
                        isExcel
                            ? 'border border-emerald-500/30 bg-emerald-500/15 text-emerald-400'
                            : 'border border-blue-500/30 bg-blue-500/15 text-blue-400'
                    }`}
                >
                    {isExcel ? <FileSpreadsheet size={40} /> : <FileText size={40} />}
                </div>
                <div className="max-w-md space-y-1.5">
                    <p className="text-lg font-bold text-white break-all">{item.name}</p>
                    {item.subtitle && <p className="text-xs text-slate-400">{item.subtitle}</p>}
                    <p className="text-xs text-slate-400">
                        {isExcel
                            ? 'Spreadsheet workbook ready — download or open externally to inspect all sheets and formulas.'
                            : 'Document ready — open in a new tab or download to inspect full contents.'}
                    </p>
                </div>
                <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
                    <a
                        href={resolvedUrl}
                        download={item.name}
                        className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2.5 text-xs font-semibold text-white shadow-sm transition hover:bg-emerald-700"
                    >
                        <Download size={15} />
                        Download {isExcel ? 'Spreadsheet' : 'Document'}
                    </a>
                    <a
                        href={resolvedUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-800 px-4 py-2.5 text-xs font-semibold text-slate-100 transition hover:bg-slate-700"
                    >
                        <ExternalLink size={15} />
                        Open in New Tab
                    </a>
                </div>
            </div>
        )
    }

    return (
        <img
            src={resolvedUrl}
            alt={item.name}
            className="h-full w-full rounded object-contain select-none"
        />
    )
}

export default function ImageLightboxModal({
    images,
    currentIndex,
    isOpen,
    onClose,
    onChangeIndex,
}: ImageLightboxModalProps) {
    const total = images.length
    const safeIndex = total > 0 ? ((currentIndex % total) + total) % total : 0
    const activeImage = total > 0 ? images[safeIndex] : null
    const resolvedActiveUrl = useResolvedMediaUrl(isOpen && activeImage ? activeImage.url : '')

    useEffect(() => {
        if (!isOpen || total === 0) return

        function handleKeyDown(event: KeyboardEvent) {
            if (event.key === 'Escape') {
                onClose()
            } else if (event.key === 'ArrowLeft' && total > 1) {
                event.preventDefault()
                onChangeIndex((safeIndex - 1 + total) % total)
            } else if (event.key === 'ArrowRight' && total > 1) {
                event.preventDefault()
                onChangeIndex((safeIndex + 1) % total)
            }
        }

        window.addEventListener('keydown', handleKeyDown)
        return () => window.removeEventListener('keydown', handleKeyDown)
    }, [isOpen, total, safeIndex, onClose, onChangeIndex])

    if (!isOpen || !activeImage) return null

    const showGalleryControls = total > 1

    return (
        <div
            role="dialog"
            aria-modal="true"
            aria-label={`Enlarged preview of ${activeImage.name}`}
            className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-3 sm:p-6 backdrop-blur-xs"
            onClick={onClose}
        >
            <div
                className="relative flex h-[78vh] w-[75vw] max-w-[92vw] min-w-[300px] flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 text-white shadow-2xl"
                onClick={e => e.stopPropagation()}
            >
                {/* Header */}
                <div className="flex items-center justify-between gap-3 border-b border-slate-800 px-5 py-3.5">
                    <div className="flex min-w-0 items-center gap-3">
                        <div className="min-w-0">
                            <p className="truncate text-sm font-bold text-white" title={activeImage.name}>
                                {activeImage.name}
                            </p>
                            {activeImage.subtitle && (
                                <p className="truncate text-xs text-slate-400">
                                    {activeImage.subtitle}
                                </p>
                            )}
                        </div>
                        {showGalleryControls && (
                            <span className="shrink-0 rounded-full border border-emerald-500/30 bg-emerald-500/15 px-2.5 py-0.5 text-xs font-semibold text-emerald-300">
                                {safeIndex + 1} / {total}
                            </span>
                        )}
                    </div>

                    <div className="flex items-center gap-1.5">
                        {showGalleryControls && (
                            <>
                                <button
                                    type="button"
                                    aria-label="Previous photo"
                                    onClick={() => onChangeIndex((safeIndex - 1 + total) % total)}
                                    className="rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700 hover:text-white cursor-pointer"
                                >
                                    Prev
                                </button>
                                <button
                                    type="button"
                                    aria-label="Next photo"
                                    onClick={() => onChangeIndex((safeIndex + 1) % total)}
                                    className="rounded-lg border border-slate-700 bg-slate-800/80 px-2.5 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700 hover:text-white cursor-pointer"
                                >
                                    Next
                                </button>
                            </>
                        )}
                        {resolvedActiveUrl && (
                            <a
                                href={resolvedActiveUrl}
                                download={activeImage.name}
                                aria-label={`Download ${activeImage.name}`}
                                title="Download file"
                                className="rounded-lg border border-slate-700 bg-slate-800/80 p-1.5 text-slate-200 transition hover:bg-slate-700 hover:text-white"
                            >
                                <Download size={16} />
                            </a>
                        )}
                        <button
                            type="button"
                            aria-label="Close image preview"
                            onClick={onClose}
                            className="shrink-0 rounded-lg p-1.5 text-slate-300 transition hover:bg-slate-800 hover:text-white cursor-pointer"
                        >
                            <X size={20} />
                        </button>
                    </div>
                </div>

                {/* Main 3/4 viewport stage */}
                <div className="relative flex min-h-0 flex-1 items-center justify-center bg-black p-3">
                    {showGalleryControls && (
                        <button
                            type="button"
                            aria-label="Swap to previous photo"
                            onClick={() => onChangeIndex((safeIndex - 1 + total) % total)}
                            className="absolute left-4 z-10 flex h-11 w-11 items-center justify-center rounded-full border border-white/20 bg-slate-900/80 text-white shadow-lg transition hover:bg-slate-800 hover:scale-105 cursor-pointer"
                        >
                            <ChevronLeft size={22} />
                        </button>
                    )}

                    <LightboxStageContent item={activeImage} resolvedUrl={resolvedActiveUrl} />

                    {showGalleryControls && (
                        <button
                            type="button"
                            aria-label="Swap to next photo"
                            onClick={() => onChangeIndex((safeIndex + 1) % total)}
                            className="absolute right-4 z-10 flex h-11 w-11 items-center justify-center rounded-full border border-white/20 bg-slate-900/80 text-white shadow-lg transition hover:bg-slate-800 hover:scale-105 cursor-pointer"
                        >
                            <ChevronRight size={22} />
                        </button>
                    )}
                </div>

                {/* Bottom Thumbnail Strip for viewing & swapping across all uploaded items */}
                {showGalleryControls && (
                    <div
                        aria-label="All uploaded files"
                        className="flex items-center gap-2.5 overflow-x-auto border-t border-slate-800 bg-slate-950/95 px-4 py-2.5"
                    >
                        <span className="shrink-0 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                            Files ({total}):
                        </span>
                        {images.map((img, idx) => {
                            const isActive = idx === safeIndex
                            return (
                                <button
                                    key={`${img.name}-${idx}`}
                                    type="button"
                                    onClick={() => onChangeIndex(idx)}
                                    aria-label={`View photo ${idx + 1}: ${img.name}`}
                                    aria-current={isActive ? 'true' : undefined}
                                    title={img.name}
                                    className={`relative h-14 w-16 shrink-0 overflow-hidden rounded-lg border-2 transition cursor-pointer ${
                                        isActive
                                            ? 'border-emerald-400 ring-2 ring-emerald-400/40 opacity-100'
                                            : 'border-slate-700 opacity-65 hover:border-slate-500 hover:opacity-100'
                                    }`}
                                >
                                    <LightboxThumbnail item={img} />
                                    <span className="absolute bottom-0.5 right-0.5 rounded bg-black/75 px-1 text-[9px] font-bold text-white">
                                        {idx + 1}
                                    </span>
                                </button>
                            )
                        })}
                    </div>
                )}
            </div>
        </div>
    )
}
