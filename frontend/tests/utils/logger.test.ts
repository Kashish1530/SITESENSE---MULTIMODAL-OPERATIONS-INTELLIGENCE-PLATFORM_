import { afterEach, describe, expect, it, vi } from 'vitest'
import { createLogger } from '../../src/utils/logger'

describe('frontend logger', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('prefixes messages with the logger scope and forwards arguments', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    createLogger('TestScope', 'debug').warn('something happened', { id: 1 })
    expect(warn).toHaveBeenCalledWith('[TestScope]', 'something happened', { id: 1 })
  })

  it('drops messages below the configured level', () => {
    const debug = vi.spyOn(console, 'log').mockImplementation(() => {})
    const info = vi.spyOn(console, 'info').mockImplementation(() => {})
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})

    const log = createLogger('TestScope', 'warn')
    log.debug('hidden')
    log.info('hidden')
    log.warn('shown')

    expect(debug).not.toHaveBeenCalled()
    expect(info).not.toHaveBeenCalled()
    expect(warn).toHaveBeenCalledTimes(1)
  })

  it('routes error entries to console.error', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {})
    createLogger('TestScope', 'error').error('boom')
    expect(error).toHaveBeenCalledWith('[TestScope]', 'boom')
  })
})
