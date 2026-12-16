export type ChatRole = 'user' | 'assistant'

export type AttachmentType = 'image' | 'video' | 'pdf' | 'excel' | 'doc'

export type ChatAttachment = {
    id: string
    name: string
    previewUrl: string
    type?: AttachmentType
    file?: File
    size?: number
    storagePath?: string
}

export type ViolationSnapshot = {
    id: string
    name: string
    previewUrl: string
    storagePath: string
    frameNo?: number
    timestampSec?: number
    severity?: string
    zoneName?: string
    alertType?: string
    className?: string
}

export type ChatCitation = {
    id: string
    title: string
    source: string
    excerpt: string
    documentTitle?: string
    sourceFile?: string
    page?: number
    sourceType?: string
    sourceId?: string
    fileUrl?: string
}

export type LiveToolStep = {
    step: number
    tool: string
    phase: 'start' | 'complete'
    label: string
    status?: string
    latencyMs?: number
}

export type TraceSpanStep = {
    span_id: string
    parent_span_id?: string | null
    trace_id: string
    service: string
    name: string
    start_offset_ms: number
    duration_ms: number
    status: string
    error?: string | null
    attributes?: Record<string, any>
}

export type ChatTicketMeta = {
    ticketId: string
    code: string
    title?: string
    status: 'proposed' | 'approved' | 'rejected' | 'resolved'
    priority?: string
    ticketType?: 'human_review' | 'remediation'
    approverName?: string
    approvedAt?: string
    dispatchedTo?: string
    dispatchedToRole?: string
    lowConfidenceCount?: number
    minConfidence?: number
    detectionSummary?: string
}

export type ChatMessage = {
    id: string
    role: ChatRole
    content: string
    createdAt: string
    attachments?: ChatAttachment[]
    citations?: ChatCitation[]
    violationSnapshots?: ViolationSnapshot[]
    ticketMeta?: ChatTicketMeta
    auditRunId?: string
    route?: string
    totalTokens?: number
    estimatedCostUsd?: number
    latencyMs?: number
    toolsCalled?: Array<Record<string, any>>
    liveToolSteps?: LiveToolStep[]
    traceId?: string
    traceSpans?: TraceSpanStep[]
    isStreamingMessage?: boolean
}

export type MockChatEvent =
    | { type: 'tool'; label: string }
    | { type: 'token'; text: string }
    | { type: 'citations'; citations: ChatCitation[] }
    | { type: 'done' }
