import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

export type NonHappyStateKind =
    | 'loading'
    | 'empty'
    | 'no_results'
    | 'service_unavailable'
    | 'permission_denied'

export type UiStateMode = 'normal' | NonHappyStateKind

export const UI_STATE_LABELS: Record<UiStateMode, string> = {
    normal: 'Live (Normal)',
    loading: 'Processing in progress',
    empty: 'No data yet',
    no_results: 'No results found',
    service_unavailable: 'Service unavailable',
    permission_denied: 'Permission denied',
}

type UiStateContextValue = {
    mode: UiStateMode
    setMode: (next: UiStateMode) => void
    resetMode: () => void
}

const VALID_MODES = new Set<UiStateMode>([
    'normal',
    'loading',
    'empty',
    'no_results',
    'service_unavailable',
    'permission_denied',
])

function readInitialModeFromUrl(): UiStateMode {
    if (typeof window === 'undefined') return 'normal'
    try {
        const param = new URLSearchParams(window.location.search).get('uiState')
        if (param && VALID_MODES.has(param as UiStateMode)) {
            return param as UiStateMode
        }
    } catch {
        // Ignore URL parsing errors
    }
    return 'normal'
}

const UiStateContext = createContext<UiStateContextValue>({
    mode: 'normal',
    setMode: () => {},
    resetMode: () => {},
})

export function UiStateProvider({
    children,
    initialMode,
}: {
    children: ReactNode
    initialMode?: UiStateMode
}) {
    const [mode, setMode] = useState<UiStateMode>(() => initialMode ?? readInitialModeFromUrl())

    useEffect(() => {
        if (initialMode !== undefined) {
            setMode(initialMode)
        }
    }, [initialMode])

    return (
        <UiStateContext.Provider
            value={{
                mode,
                setMode,
                resetMode: () => setMode('normal'),
            }}
        >
            {children}
        </UiStateContext.Provider>
    )
}

export function useUiState(): UiStateContextValue {
    return useContext(UiStateContext)
}
