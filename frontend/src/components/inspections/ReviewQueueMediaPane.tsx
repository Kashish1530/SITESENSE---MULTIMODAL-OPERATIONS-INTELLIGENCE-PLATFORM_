import { useEffect, useState } from 'react'
import { Eye, FileText, Film, Image as ImageIcon, Maximize2, ScanSearch } from 'lucide-react'
import type { BackendReviewQueueItem } from '../../api/client'
import { useAuthenticatedMediaState } from '../../utils/authenticatedMedia'
import type { LightboxImage } from '../common/ImageLightboxModal'
import { inferLightboxMediaType } from '../common/ImageLightboxModal'

type Props = {
    item: BackendReviewQueueItem
    fallbackUrl?: string
    onInspectMedia: (media: LightboxImage) => void
}

function isImageFilename(name?: string | null, mediaType?: string | null): boolean {
    if ((mediaType || '').toLowerCase() === 'image') return true
    if (!name) return false
    return /\.(png|jpe?g|webp|gif|bmp)$/i.test(name)
}

function isVideoFilename(name?: string | null, mediaType?: string | null): boolean {
    if ((mediaType || '').toLowerCase() === 'video') return true
    if (!name) return false
    return /\.(mp4|mov|avi|webm|mkv)$/i.test(name)
}

export default function ReviewQueueMediaPane({
    item,
    fallbackUrl,
    onInspectMedia,
}: Props) {
    const hasAnnotated = Boolean(item.annotated_media_url)
    const [viewMode, setViewMode] = useState<'source' | 'annotated'>('source')
    const [naturalSize, setNaturalSize] = useState<{ w: number; h: number }>({
        w: 0,
        h: 0,
    })

    useEffect(() => {
        setViewMode('source')
        setNaturalSize({ w: 0, h: 0 })
    }, [item.id])

    const sourceUrl = item.media_url || fallbackUrl || ''
    const primaryRawUrl =
        viewMode === 'annotated' && item.annotated_media_url
            ? item.annotated_media_url
            : sourceUrl
    const primaryMedia = useAuthenticatedMediaState(primaryRawUrl)
    const fallbackCandidateUrl =
        !primaryMedia.loading && !primaryMedia.src
            ? viewMode === 'source'
                ? (fallbackUrl && fallbackUrl !== primaryRawUrl
                    ? fallbackUrl
                    : item.annotated_media_url || '')
                : sourceUrl
            : ''
    const fallbackMedia = useAuthenticatedMediaState(fallbackCandidateUrl)
    const activeRawUrl =
        fallbackMedia.src && fallbackCandidateUrl ? fallbackCandidateUrl : primaryRawUrl
    const resolvedSrc = primaryMedia.src || fallbackMedia.src
    const isMediaLoading =
        primaryMedia.loading || (Boolean(fallbackCandidateUrl) && fallbackMedia.loading)
    const mediaError =
        !resolvedSrc && !isMediaLoading
            ? fallbackMedia.error || primaryMedia.error
            : null

    const filename =
        item.media_filename ||
        (item.media_id ? `media-${item.media_id.slice(0, 8)}` : 'Source Media')
    const isVideo = isVideoFilename(filename, item.media_type)
    const isImage = !isVideo && isImageFilename(filename, item.media_type)
    const isPdf = !isVideo && !isImage && filename.toLowerCase().endsWith('.pdf')

    const bboxRaw = item.original_payload?.bbox
    const bbox =
        Array.isArray(bboxRaw) && bboxRaw.length === 4
            ? bboxRaw.map(v => Number(v))
            : null
    const canDrawBbox =
        viewMode === 'source' &&
        isImage &&
        bbox !== null &&
        bbox.every(Number.isFinite) &&
        naturalSize.w > 0 &&
        naturalSize.h > 0 &&
        bbox[2] > bbox[0] &&
        bbox[3] > bbox[1]

    const openLightbox = () => {
        if (!activeRawUrl) return
        onInspectMedia({
            url: activeRawUrl,
            name: filename,
            subtitle: item.site_name
                ? `${item.site_name} · ${item.title}`
                : item.title,
            mediaType: inferLightboxMediaType({ name: filename }),
        })
    }

    return (
        <div
            data-testid="review-source-media-pane"
            className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-slate-50/70"
        >
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/80 bg-white px-3.5 py-2.5">
                <div className="flex min-w-0 items-center gap-2">
                    {isVideo ? (
                        <Film className="h-4 w-4 shrink-0 text-indigo-600" />
                    ) : isImage ? (
                        <ImageIcon className="h-4 w-4 shrink-0 text-emerald-600" />
                    ) : (
                        <FileText className="h-4 w-4 shrink-0 text-amber-600" />
                    )}
                    <span className="truncate text-xs font-semibold text-slate-800">
                        Source Media: {filename}
                    </span>
                </div>

                <div className="flex items-center gap-1.5">
                    {hasAnnotated && (
                        <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-[11px] font-medium">
                            <button
                                type="button"
                                onClick={() => setViewMode('source')}
                                className={`rounded-md px-2 py-0.5 transition ${
                                    viewMode === 'source'
                                        ? 'bg-white text-slate-900 shadow-xs'
                                        : 'text-slate-600 hover:text-slate-900'
                                }`}
                            >
                                Original
                            </button>
                            <button
                                type="button"
                                onClick={() => setViewMode('annotated')}
                                className={`rounded-md px-2 py-0.5 transition ${
                                    viewMode === 'annotated'
                                        ? 'bg-white text-slate-900 shadow-xs'
                                        : 'text-slate-600 hover:text-slate-900'
                                }`}
                            >
                                Annotated
                            </button>
                        </div>
                    )}

                    {activeRawUrl && (
                        <button
                            type="button"
                            onClick={openLightbox}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                        >
                            <Maximize2 className="h-3 w-3" />
                            Inspect
                        </button>
                    )}
                </div>
            </div>

            <div className="relative flex min-h-[240px] flex-1 items-center justify-center bg-slate-900/5 p-3">
                {resolvedSrc && isImage ? (
                    <div className="relative inline-block max-h-72 max-w-full">
                        <img
                            src={resolvedSrc}
                            alt={`Source media for ${item.title}`}
                            onLoad={e => {
                                const img = e.currentTarget
                                if (img.naturalWidth > 0 && img.naturalHeight > 0) {
                                    setNaturalSize({
                                        w: img.naturalWidth,
                                        h: img.naturalHeight,
                                    })
                                }
                            }}
                            className="max-h-72 w-auto max-w-full rounded-lg border border-slate-200 object-contain shadow-xs"
                        />
                        {canDrawBbox && bbox && (
                            <div
                                aria-label="Detection bounding box highlight"
                                className="pointer-events-none absolute rounded border-2 border-amber-400 bg-amber-400/10 shadow-[0_0_0_1px_rgba(0,0,0,0.35)]"
                                style={{
                                    left: `${(bbox[0] / naturalSize.w) * 100}%`,
                                    top: `${(bbox[1] / naturalSize.h) * 100}%`,
                                    width: `${((bbox[2] - bbox[0]) / naturalSize.w) * 100}%`,
                                    height: `${((bbox[3] - bbox[1]) / naturalSize.h) * 100}%`,
                                }}
                            />
                        )}
                    </div>
                ) : resolvedSrc && isVideo ? (
                    <video
                        src={resolvedSrc}
                        controls
                        className="max-h-72 w-full rounded-lg border border-slate-200 bg-black"
                    />
                ) : resolvedSrc && isPdf ? (
                    <iframe
                        src={resolvedSrc}
                        title={`Document preview ${filename}`}
                        className="h-72 w-full rounded-lg border border-slate-200 bg-white"
                    />
                ) : (
                    <div className="flex max-w-sm flex-col items-center gap-2 rounded-xl border border-dashed border-slate-300 bg-white px-5 py-6 text-center">
                        <div className="flex h-10 w-10 items-center justify-center rounded-full bg-slate-100 text-slate-600">
                            {item.item_type === 'detection' ? (
                                <ScanSearch className="h-5 w-5" />
                            ) : (
                                <FileText className="h-5 w-5" />
                            )}
                        </div>
                        <p className="text-xs font-semibold text-slate-800">
                            {filename}
                        </p>
                        <p className="text-[11px] text-slate-500">
                            {isMediaLoading
                                ? 'Loading authenticated media preview or document snippet...'
                                : mediaError
                                  ? 'Source image could not be loaded on this server. Ensure shared MinIO is running or re-upload from this host.'
                                  : item.media_url
                                    ? 'Loading authenticated media preview or document snippet...'
                                    : 'No image thumbnail attached; review extracted metadata on the right.'}
                        </p>
                        {activeRawUrl && (!isImage || !mediaError) && (
                            <button
                                type="button"
                                onClick={openLightbox}
                                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-slate-800"
                            >
                                <Eye className="h-3.5 w-3.5" />
                                Open Source Document
                            </button>
                        )}
                    </div>
                )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/80 bg-white px-3.5 py-2 text-[11px] text-slate-500">
                <span>
                    {item.site_name || (item.site_id ? `Site ${item.site_id.slice(0, 8)}` : 'Site linked')}
                </span>
                {bbox && (
                    <span className="font-mono text-[10px] text-slate-600">
                        bbox [{bbox.map(n => Math.round(n)).join(', ')}]
                        {item.original_payload?.zone
                            ? ` · Zone: ${String(item.original_payload.zone)}`
                            : ''}
                    </span>
                )}
            </div>
        </div>
    )
}
