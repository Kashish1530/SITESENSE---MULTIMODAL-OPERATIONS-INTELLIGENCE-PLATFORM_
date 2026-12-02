import { useEffect } from 'react'
import { X } from 'lucide-react'

export interface LightboxImage {
    url: string
    name: string
    subtitle?: string
}

interface ImageLightboxModalProps {
    image: LightboxImage | null
    onClose: () => void
}

export default function ImageLightboxModal({
    image,
    onClose,
}: ImageLightboxModalProps) {
    useEffect(() => {
        if (!image) return

        function handleKeyDown(event: KeyboardEvent) {
            if (event.key === 'Escape') {
                onClose()
            }
        }

        window.addEventListener('keydown', handleKeyDown)
        return () => window.removeEventListener('keydown', handleKeyDown)
    }, [image, onClose])

    if (!image) return null

    return (
        <div
            role="dialog"
            aria-modal="true"
            aria-label={`Enlarged preview of ${image.name}`}
            className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/80 p-4 backdrop-blur-xs"
            onClick={onClose}
        >
            <div
                className="relative flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 text-white shadow-2xl"
                onClick={e => e.stopPropagation()}
            >
                <div className="flex items-center justify-between gap-3 border-b border-slate-800 px-4 py-3">
                    <div className="min-w-0">
                        <p className="truncate text-sm font-bold text-white" title={image.name}>
                            {image.name}
                        </p>
                        {image.subtitle && (
                            <p className="truncate text-xs text-slate-400">
                                {image.subtitle}
                            </p>
                        )}
                    </div>
                    <button
                        type="button"
                        aria-label="Close image preview"
                        onClick={onClose}
                        className="shrink-0 rounded-lg p-1.5 text-slate-300 transition hover:bg-slate-800 hover:text-white cursor-pointer"
                    >
                        <X size={18} />
                    </button>
                </div>
                <div className="flex items-center justify-center bg-black p-2">
                    <img
                        src={image.url}
                        alt={image.name}
                        className="max-h-[78vh] max-w-full rounded object-contain"
                    />
                </div>
            </div>
        </div>
    )
}
