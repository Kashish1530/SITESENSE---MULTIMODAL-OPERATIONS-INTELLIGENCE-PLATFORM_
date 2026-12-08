import type { ReactNode } from 'react'
import {
    FolderOpen,
    Loader2,
    RefreshCw,
    RotateCcw,
    SearchX,
    ServerCrash,
    ShieldAlert,
} from 'lucide-react'
import { ApiException } from '../../api/client'
import type { NonHappyStateKind } from '../../contexts/UiStateContext'

export type ClassifiedApiError = {
    kind: 'permission_denied' | 'service_unavailable'
    message: string
}

/**
 * Classifies an API / network exception into either Permission Denied (401/403)
 * or Service Unavailable (5xx, timeout, offline / network failure).
 */
export function classifyApiError(
    error: unknown,
    fallbackMessage = 'Unable to reach the SiteSense backend service. Please try again.',
): ClassifiedApiError {
    if (error instanceof ApiException) {
        if (error.status === 403 || error.status === 401) {
            return {
                kind: 'permission_denied',
                message:
                    error.message ||
                    'You do not have permission to view or modify this resource.',
            }
        }
        return {
            kind: 'service_unavailable',
            message: error.message || fallbackMessage,
        }
    }

    const status = (error as any)?.status
    if (status === 403 || status === 401) {
        return {
            kind: 'permission_denied',
            message:
                (error as any)?.message ||
                'You do not have permission to view or modify this resource.',
        }
    }

    const rawMsg = error instanceof Error ? error.message : String(error || '')
    if (/403|forbidden|permission denied|unauthorized/i.test(rawMsg)) {
        return {
            kind: 'permission_denied',
            message: rawMsg || 'Permission denied for this operation.',
        }
    }

    return {
        kind: 'service_unavailable',
        message: rawMsg || fallbackMessage,
    }
}

export type ScreenStateProps = {
    kind: NonHappyStateKind
    title?: string
    description?: string
    actionLabel?: string
    onAction?: () => void
    secondaryActionLabel?: string
    onSecondaryAction?: () => void
    compact?: boolean
    extra?: ReactNode
}

const DEFAULT_CONFIG: Record<
    NonHappyStateKind,
    {
        title: string
        description: string
        containerClass: string
        iconWrapClass: string
        Icon: typeof Loader2
        isAlert: boolean
    }
> = {
    loading: {
        title: 'Processing in progress',
        description: 'Syncing records and running backend verification checks...',
        containerClass: 'border-sky-200 bg-sky-50/60 text-sky-900',
        iconWrapClass: 'bg-sky-100 text-sky-700',
        Icon: Loader2,
        isAlert: false,
    },
    empty: {
        title: 'No data yet',
        description: 'Nothing has been recorded in this workspace yet.',
        containerClass: 'border-dashed border-slate-300 bg-white text-slate-900',
        iconWrapClass: 'bg-slate-100 text-slate-600',
        Icon: FolderOpen,
        isAlert: false,
    },
    no_results: {
        title: 'No results found',
        description: 'No items match the current search query or filter criteria.',
        containerClass: 'border-dashed border-amber-300 bg-amber-50/40 text-slate-900',
        iconWrapClass: 'bg-amber-100 text-amber-700',
        Icon: SearchX,
        isAlert: false,
    },
    service_unavailable: {
        title: 'Service unavailable',
        description:
            'The SiteSense service or database is temporarily unreachable. Please retry in a moment.',
        containerClass: 'border-rose-200 bg-rose-50/70 text-rose-950',
        iconWrapClass: 'bg-rose-100 text-rose-700',
        Icon: ServerCrash,
        isAlert: true,
    },
    permission_denied: {
        title: 'Permission denied',
        description:
            'Your current role does not have permission to access this screen or action.',
        containerClass: 'border-amber-300 bg-amber-50/80 text-amber-950',
        iconWrapClass: 'bg-amber-100 text-amber-800',
        Icon: ShieldAlert,
        isAlert: true,
    },
}

export default function ScreenState({
    kind,
    title,
    description,
    actionLabel,
    onAction,
    secondaryActionLabel,
    onSecondaryAction,
    compact = false,
    extra,
}: ScreenStateProps) {
    const cfg = DEFAULT_CONFIG[kind]
    const Icon = cfg.Icon

    return (
        <div
            role={cfg.isAlert ? 'alert' : 'status'}
            aria-live={cfg.isAlert ? 'assertive' : 'polite'}
            data-screen-state={kind}
            className={`rounded-2xl border ${cfg.containerClass} ${
                compact ? 'p-4' : 'p-8 sm:p-10'
            }`}
        >
            <div
                className={
                    compact
                        ? 'flex flex-wrap items-center justify-between gap-3'
                        : 'mx-auto flex max-w-md flex-col items-center text-center'
                }
            >
                <div className={compact ? 'flex items-center gap-3' : 'flex flex-col items-center'}>
                    <div
                        className={`flex shrink-0 items-center justify-center rounded-xl ${
                            cfg.iconWrapClass
                        } ${compact ? 'h-10 w-10' : 'h-12 w-12'}`}
                    >
                        <Icon
                            size={compact ? 20 : 24}
                            className={kind === 'loading' ? 'animate-spin' : undefined}
                        />
                    </div>
                    <div className={compact ? '' : 'mt-4'}>
                        <h3 className="text-base font-bold">{title ?? cfg.title}</h3>
                        <p className="mt-1 text-sm opacity-85">
                            {description ?? cfg.description}
                        </p>
                    </div>
                </div>

                {(onAction || onSecondaryAction) && (
                    <div className={`flex flex-wrap items-center gap-2 ${compact ? '' : 'mt-5 justify-center'}`}>
                        {onAction && actionLabel && (
                            <button
                                type="button"
                                onClick={onAction}
                                className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 shadow-xs transition hover:bg-slate-50"
                            >
                                {kind === 'service_unavailable' ? (
                                    <RefreshCw size={14} />
                                ) : kind === 'no_results' ? (
                                    <RotateCcw size={14} />
                                ) : null}
                                {actionLabel}
                            </button>
                        )}
                        {onSecondaryAction && secondaryActionLabel && (
                            <button
                                type="button"
                                onClick={onSecondaryAction}
                                className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-slate-800"
                            >
                                {secondaryActionLabel}
                            </button>
                        )}
                    </div>
                )}
            </div>
            {extra}
        </div>
    )
}
