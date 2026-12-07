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

export function useAuthenticatedMediaSrc(rawUrl?: string | null): string {
    const [resolvedSrc, setResolvedSrc] = useState('')

    useEffect(() => {
        if (!rawUrl) {
            setResolvedSrc('')
            return
        }

        const fullUrl = resolveApiMediaUrl(rawUrl)
        if (
            rawUrl.startsWith('data:') ||
            rawUrl.startsWith('blob:') ||
            !rawUrl.includes('/api/v1/')
        ) {
            setResolvedSrc(fullUrl)
            return
        }

        const token = getStoredAccessToken()
        if (!token) {
            setResolvedSrc(fullUrl)
            return
        }

        let cancelled = false
        let objectUrl = ''

        fetch(fullUrl, { headers: { Authorization: `Bearer ${token}` } })
            .then(res => (res.ok ? res.blob() : null))
            .then(blob => {
                if (!blob || cancelled) return
                if (typeof URL.createObjectURL === 'function') {
                    objectUrl = URL.createObjectURL(blob)
                    setResolvedSrc(objectUrl)
                } else {
                    setResolvedSrc(fullUrl)
                }
            })
            .catch(() => {
                if (!cancelled) setResolvedSrc('')
            })

        return () => {
            cancelled = true
            if (objectUrl && typeof URL.revokeObjectURL === 'function') {
                URL.revokeObjectURL(objectUrl)
            }
        }
    }, [rawUrl])

    return resolvedSrc
}
