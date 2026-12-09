import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import AgentTracePanel from '../../src/components/chat/AgentTracePanel'
import type { ChatMessage } from '../../src/chat/types'

afterEach(() => {
    cleanup()
})

describe('AgentTracePanel end-to-end span waterfall (7.4)', () => {
    it('renders trace_id and multi-service request spans with timings and error diagnostics', () => {
        const message: ChatMessage = {
            id: 'msg-trace-1',
            role: 'assistant',
            content: 'Grounded compliance reply.',
            createdAt: '2026-12-07T12:00:00Z',
            route: 'hybrid',
            totalTokens: 320,
            estimatedCostUsd: 0.0005,
            latencyMs: 412,
            traceId: 'abc123trace456',
            traceSpans: [
                {
                    span_id: 'sp-api',
                    parent_span_id: null,
                    trace_id: 'abc123trace456',
                    service: 'api',
                    name: 'http.POST /api/v1/chat/sessions/1/messages',
                    start_offset_ms: 0,
                    duration_ms: 412,
                    status: 'ok',
                },
                {
                    span_id: 'sp-agent',
                    parent_span_id: 'sp-api',
                    trace_id: 'abc123trace456',
                    service: 'agent',
                    name: 'agent.orchestrator',
                    start_offset_ms: 5,
                    duration_ms: 390,
                    status: 'ok',
                },
                {
                    span_id: 'sp-tool',
                    parent_span_id: 'sp-agent',
                    trace_id: 'abc123trace456',
                    service: 'tool',
                    name: 'tool.search_policies',
                    start_offset_ms: 30,
                    duration_ms: 185,
                    status: 'ok',
                },
                {
                    span_id: 'sp-model',
                    parent_span_id: 'sp-agent',
                    trace_id: 'abc123trace456',
                    service: 'model',
                    name: 'model.groq.qwen/qwen3.8-27b',
                    start_offset_ms: 220,
                    duration_ms: 165,
                    status: 'error',
                    error: 'Fallback to secondary model after 429',
                },
            ],
            toolsCalled: [
                {
                    tool: 'search_policies',
                    arguments: { query: 'walkway clearance' },
                    result: { found: true },
                    status: 'success',
                    latency_ms: 185,
                },
            ],
        }

        render(<AgentTracePanel message={message} />)

        fireEvent.click(screen.getByRole('button', { name: /Agent Trace/i }))

        expect(screen.getByText('abc123trace456')).toBeInTheDocument()
        expect(screen.getByText(/End-to-End Request Spans \(4\)/i)).toBeInTheDocument()
        expect(screen.getByText('tool.search_policies')).toBeInTheDocument()
        expect(screen.getByText('model.groq.qwen/qwen3.8-27b')).toBeInTheDocument()
        expect(screen.getByText('Fallback to secondary model after 429')).toBeInTheDocument()
    })
})
