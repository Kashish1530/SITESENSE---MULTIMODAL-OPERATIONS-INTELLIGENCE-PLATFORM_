import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, X } from 'lucide-react'
import { API_BASE_URL, getStoredAccessToken } from '../../api/client'

export interface LightboxImage {
    url: string
    name: string
    subtitle?: string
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

function LightboxPhotoImg({
    rawUrl,
    alt,
    className,
}: {
    rawUrl: string
    alt: string
    className: string
}) {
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

    return <img src={resolvedUrl} alt={alt} className={className} />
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

                {/* Main 3/4 viewport image stage */}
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

                    <LightboxPhotoImg
                        rawUrl={activeImage.url}
                        alt={activeImage.name}
                        className="h-full w-full rounded object-contain select-none"
                    />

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

                {/* Bottom Thumbnail Strip for viewing & swapping across all uploaded photos */}
                {showGalleryControls && (
                    <div
                        aria-label="All uploaded photos"
                        className="flex items-center gap-2.5 overflow-x-auto border-t border-slate-800 bg-slate-950/95 px-4 py-2.5"
                    >
                        <span className="shrink-0 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                            Photos ({total}):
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
                                    <LightboxPhotoImg
                                        rawUrl={img.url}
                                        alt={img.name}
                                        className="h-full w-full object-cover"
                                    />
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
