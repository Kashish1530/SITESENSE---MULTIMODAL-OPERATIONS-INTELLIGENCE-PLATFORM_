// Lightweight frontend logger.
//
// Logs stay in the browser (the devtools console). Nothing is persisted or
// sent to a backend, so this never touches the database.
//
// Level filtering:
//   - VITE_LOG_LEVEL=debug|info|warn|error overrides everything
//   - otherwise debug in dev builds, warn in production builds

export type LogLevel = 'debug' | 'info' | 'warn' | 'error'

export type Logger = Record<LogLevel, (...args: unknown[]) => void>

const LEVEL_PRIORITY: Record<LogLevel, number> = {
    debug: 10,
    info: 20,
    warn: 30,
    error: 40,
}

function isLogLevel(value: string | undefined): value is LogLevel {
    return value === 'debug' || value === 'info' || value === 'warn' || value === 'error'
}

type RuntimeEnv = {
    DEV?: boolean
    VITE_LOG_LEVEL?: string
}

function resolveDefaultLevel(): LogLevel {
    const env = (import.meta as ImportMeta & { env?: RuntimeEnv }).env
    const envLevel = env?.VITE_LOG_LEVEL?.toLowerCase()
    if (isLogLevel(envLevel)) return envLevel
    return env?.DEV ? 'debug' : 'warn'
}

const defaultLevel = resolveDefaultLevel()

export function createLogger(scope: string, level: LogLevel = defaultLevel): Logger {
    const prefix = `[${scope}]`
    const minimum = LEVEL_PRIORITY[level]

    const emit = (entryLevel: LogLevel, args: unknown[]) => {
        if (LEVEL_PRIORITY[entryLevel] < minimum) return
        const method = entryLevel === 'debug' ? 'log' : entryLevel
        console[method](prefix, ...args)
    }

    return {
        debug: (...args) => emit('debug', args),
        info: (...args) => emit('info', args),
        warn: (...args) => emit('warn', args),
        error: (...args) => emit('error', args),
    }
}

export const logger = createLogger('app')
