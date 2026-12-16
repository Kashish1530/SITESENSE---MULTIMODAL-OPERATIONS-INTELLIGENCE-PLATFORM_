import { useEffect, useState } from 'react'
import { API_BASE_URL, getStoredAccessToken } from '../api/client'

export function resolveApiMediaUrl(path?: string | null): string {
    if (!path) return ''
    if (
        path.startsWith('http://') ||
        path.startsWith('https://') ||
        path.startsWith('blob:') ||
        path.startsWith('data:')
    ) {
        return path
    }
    const base = API_BASE_URL.replace(/\/api\/v1\/?$/, '')
    return `${base}${path.startsWith('/') ? '' : '/'}${path}`
}

export type AuthenticatedMediaState = {
    src: string
    loading: boolean
    error: string | null
}

export function useAuthenticatedMediaState(
    rawUrl?: string | null,
): AuthenticatedMediaState {
    const syncResolve = (url?: string | null): AuthenticatedMediaState | null => {
        if (!url) return { src: '', loading: false, error: null }
        const fullUrl = resolveApiMediaUrl(url)
        if (
            url.startsWith('data:') ||
            url.startsWith('blob:') ||
            !url.includes('/api/v1/') ||
            !getStoredAccessToken()
        ) {
            return { src: fullUrl, loading: false, error: null }
        }
        return null
    }

    const [state, setState] = useState<AuthenticatedMediaState>(
        () => syncResolve(rawUrl) ?? { src: '', loading: true, error: null },
    )

    useEffect(() => {
        const immediate = syncResolve(rawUrl)
        if (immediate) {
            setState(prev =>
                prev.src === immediate.src &&
                prev.loading === immediate.loading &&
                prev.error === immediate.error
                    ? prev
                    : immediate,
            )
            return
        }

        const fullUrl = resolveApiMediaUrl(rawUrl)
        const token = getStoredAccessToken()
        if (!token) return

        let cancelled = false
        let objectUrl = ''
        setState({ src: '', loading: true, error: null })

        fetch(fullUrl, { headers: { Authorization: `Bearer ${token}` } })
            .then(async res => {
                if (!res.ok) {
                    throw new Error(`HTTP ${res.status}`)
                }
                return res.blob()
            })
            .then(blob => {
                if (!blob || cancelled) return
                if (typeof URL.createObjectURL === 'function') {
                    objectUrl = URL.createObjectURL(blob)
                    setState({ src: objectUrl, loading: false, error: null })
                } else {
                    setState({ src: fullUrl, loading: false, error: null })
                }
            })
            .catch(err => {
                if (!cancelled) {
                    setState({
                        src: '',
                        loading: false,
                        error:
                            err instanceof Error
                                ? err.message
                                : 'Media preview unavailable',
                    })
                }
            })

        return () => {
            cancelled = true
            if (objectUrl && typeof URL.revokeObjectURL === 'function') {
                URL.revokeObjectURL(objectUrl)
            }
        }
    }, [rawUrl])

    return state
}

export function useAuthenticatedMediaSrc(rawUrl?: string | null): string {
    return useAuthenticatedMediaState(rawUrl).src
}
