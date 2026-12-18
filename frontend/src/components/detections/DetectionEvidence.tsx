import { useEffect, useRef, useState } from 'react'

import {
  fetchAnnotatedMediaBlobApi,
  fetchMediaBlobApi,
} from '../../api/client'
import { scaleBboxToPercent } from '../../detections/detectionReport'

type EvidenceState = 'loading' | 'ready' | 'unavailable' | 'unsupported'

type Props = {
  mediaId: string
  mediaType: string
  annotatedAvailable: boolean
  bbox: number[]
  frameNo?: number | null
  timestampSec?: number | null
  filename?: string | null
}

export default function DetectionEvidence({
  mediaId,
  mediaType,
  annotatedAvailable,
  bbox,
  frameNo,
  timestampSec,
  filename,
}: Props) {
  const videoRef = useRef<HTMLVideoElement>(null)
  const [state, setState] = useState<EvidenceState>('loading')
  const [objectUrl, setObjectUrl] = useState('')
  const [source, setSource] = useState<'annotated' | 'original'>('original')
  const [retryToken, setRetryToken] = useState(0)
  const [naturalSize, setNaturalSize] = useState({ width: 0, height: 0 })
  const createdUrlRef = useRef('')

  const visual = mediaType === 'image' || mediaType === 'video'

  useEffect(() => {
    let active = true
    createdUrlRef.current = ''
    setObjectUrl('')
    setNaturalSize({ width: 0, height: 0 })

    if (!visual) {
      setState('unsupported')
      return () => {
        active = false
      }
    }

    async function load() {
      setState('loading')

      if (annotatedAvailable) {
        try {
          const blob = await fetchAnnotatedMediaBlobApi(mediaId)
          if (!active) return
          const url = URL.createObjectURL(blob)
          createdUrlRef.current = url
          setSource('annotated')
          setObjectUrl(url)
          setState('ready')
          return
        } catch {
          // Fall through to the original media. Missing annotations are
          // expected and are not a hard failure.
        }
      }

      try {
        const blob = await fetchMediaBlobApi(mediaId)
        if (!active) return
        const url = URL.createObjectURL(blob)
        createdUrlRef.current = url
        setSource('original')
        setObjectUrl(url)
        setState('ready')
      } catch {
        if (!active) return
        setState('unavailable')
      }
    }

    void load()

    return () => {
      active = false
      if (createdUrlRef.current) {
        URL.revokeObjectURL(createdUrlRef.current)
        createdUrlRef.current = ''
      }
    }
  }, [mediaId, annotatedAvailable, visual, retryToken])

  function retry() {
    setRetryToken(value => value + 1)
  }

  const bboxStyle =
    mediaType === 'image'
      ? scaleBboxToPercent(bbox, naturalSize.width, naturalSize.height)
      : null

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-600">
          Evidence
        </p>
        {state === 'ready' && (
          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-medium text-emerald-800">
            {source === 'annotated' ? 'Annotated' : 'Original media'}
          </span>
        )}
      </div>

      <p className="mt-1 truncate text-xs text-slate-500" title={filename || mediaId}>
        {filename || 'Linked media'} · {mediaId.slice(0, 8)}
        {frameNo !== null && frameNo !== undefined
          ? ` · Frame ${frameNo}`
          : ''}
        {timestampSec !== null && timestampSec !== undefined
          ? ` · ${timestampSec.toFixed(2)}s`
          : ''}
      </p>

      <div className="mt-2.5">
        {state === 'loading' && (
          <div
            role="status"
            className="flex min-h-32 items-center justify-center rounded-lg border border-dashed border-slate-300 bg-white px-4 py-5 text-xs text-slate-500"
          >
            Loading evidence…
          </div>
        )}

        {state === 'unsupported' && (
          <div
            role="alert"
            className="rounded-lg border border-dashed border-slate-300 bg-white px-3.5 py-4 text-xs text-slate-600"
          >
            The linked media is a document, so there is no image or video
            frame to display.
          </div>
        )}

        {state === 'unavailable' && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-dashed border-amber-300 bg-amber-50/80 px-3.5 py-3 text-xs text-amber-900"
          >
            <p className="min-w-0 flex-1">
              Evidence unavailable. Neither the annotated nor the original
              media file could be loaded.
            </p>
            <button
              type="button"
              onClick={retry}
              className="shrink-0 rounded-md border border-amber-400 bg-white px-2.5 py-1 text-xs font-semibold text-amber-900 hover:bg-amber-100"
            >
              Retry evidence
            </button>
          </div>
        )}

        {state === 'ready' && objectUrl && mediaType === 'image' && (
          <div className="relative overflow-hidden rounded-lg border border-slate-200 bg-slate-950">
            <img
              src={objectUrl}
              alt={
                annotatedAvailable
                  ? 'Annotated detection evidence'
                  : 'Original detection evidence'
              }
              className="mx-auto block max-h-72 w-full object-contain"
              onLoad={event => {
                setNaturalSize({
                  width: event.currentTarget.naturalWidth,
                  height: event.currentTarget.naturalHeight,
                })
              }}
            />
            {bboxStyle && (
              <div
                aria-hidden="true"
                data-testid="detection-bbox"
                className="pointer-events-none absolute border-2 border-red-500"
                style={{
                  left: `${bboxStyle.left}%`,
                  top: `${bboxStyle.top}%`,
                  width: `${bboxStyle.width}%`,
                  height: `${bboxStyle.height}%`,
                }}
              />
            )}
          </div>
        )}

        {state === 'ready' && objectUrl && mediaType === 'video' && (
          <div className="overflow-hidden rounded-lg border border-slate-200 bg-black">
            <video
              ref={videoRef}
              src={objectUrl}
              controls
              preload="metadata"
              onLoadedMetadata={event => {
                const video = event.currentTarget
                if (
                  timestampSec !== null &&
                  timestampSec !== undefined &&
                  Number.isFinite(video.duration) &&
                  video.duration > 0
                ) {
                  try {
                    video.currentTime = Math.min(timestampSec, video.duration)
                  } catch {
                    // Seek unsupported in this browser; frame label above still applies.
                  }
                }
              }}
              className="block h-auto w-full"
              aria-label="Detection video evidence"
            />
          </div>
        )}
      </div>
    </div>
  )
}
