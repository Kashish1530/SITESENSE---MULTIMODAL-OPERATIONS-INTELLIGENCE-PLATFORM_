import { useEffect, useRef, useState } from 'react'
import {
    BookOpen,
    Bot,
    LoaderCircle,
    Maximize2,
    MessageSquare,
    Paperclip,
    Send,
    User,
    X,
} from 'lucide-react'
import {
    createChatSessionApi,
    getStoredAccessToken,
    sendChatMessageApi,
    sendChatMessageStreamApi,
    uploadChatAttachmentApi,
} from '../../api/client'
import type { ChatAttachment, ChatCitation, ChatMessage } from '../../chat/types'
import type { DemoUser } from '../../data/users'
import ViolationSnapshotsGallery, {
    mapViolationSnapshots,
} from './ViolationSnapshotsGallery'
import AgentTracePanel from './AgentTracePanel'
import { createLogger } from '../../utils/logger'

const log = createLogger('FieldAgentChat')

type FieldAgentChatWidgetProps = {
    currentUser: DemoUser
    siteName?: string
    onOpenFullChat: () => void
    externalOpenSignal?: number
    initialPrompt?: string
}

function createId() {
    return globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random()}`
}

const QUICK_PROMPTS = [
    'What PPE is required in active material-handling zones?',
    'Summarize walkway clearance rules for forklift bays',
    'How should I log a spill or blocked fire exit?',
]

export default function FieldAgentChatWidget({
    currentUser,
    siteName,
    onOpenFullChat,
    externalOpenSignal = 0,
    initialPrompt = '',
}: FieldAgentChatWidgetProps) {
    const [isOpen, setIsOpen] = useState(false)
    const [input, setInput] = useState('')
    const [attachments, setAttachments] = useState<ChatAttachment[]>([])
    const [isStreaming, setIsStreaming] = useState(false)
    const [activeCite, setActiveCite] = useState<ChatCitation | null>(null)
    const [messages, setMessages] = useState<ChatMessage[]>([
        {
            id: createId(),
            role: 'assistant',
            content: `Hi ${currentUser.name.split(' ')[0]}! I am your SiteSense AI Operations Agent${siteName ? ` for ${siteName}` : ''}. Ask me safety policy questions, upload site photos/videos/PDFs for instant inspection guidance, or expand to the full Intelligence Chat.`,
            createdAt: new Date().toISOString(),
        },
    ])

    const backendSessionId = useRef<string | null>(null)
    const fileInputRef = useRef<HTMLInputElement>(null)
    const bottomRef = useRef<HTMLDivElement>(null)
    const objectUrls = useRef(new Set<string>())

    useEffect(() => {
        if (externalOpenSignal > 0) {
            setIsOpen(true)
            if (initialPrompt) {
                setInput(initialPrompt)
            }
        }
    }, [externalOpenSignal, initialPrompt])

    useEffect(() => {
        if (isOpen) {
            bottomRef.current?.scrollIntoView?.({ behavior: 'smooth' })
        }
    }, [messages, isOpen])

    useEffect(() => {
        const urls = objectUrls.current
        return () => {
            urls.forEach(url => URL.revokeObjectURL(url))
            urls.clear()
        }
    }, [])

    function handlePickFiles(fileList: FileList | null) {
        if (!fileList) return
        const picked = Array.from(fileList).slice(0, 4 - attachments.length)
        const next: ChatAttachment[] = picked.map(file => {
            const previewUrl = URL.createObjectURL(file)
            objectUrls.current.add(previewUrl)
            const type = file.type.startsWith('video/')
                ? 'video'
                : file.type === 'application/pdf'
                  ? 'pdf'
                  : /\.(xlsx|xls|csv)$/i.test(file.name)
                    ? 'excel'
                    : 'image'
            return {
                id: createId(),
                name: file.name,
                previewUrl,
                type,
                file,
                size: file.size,
            }
        })
        setAttachments(prev => [...prev, ...next])
    }

    async function handleSend(customPrompt?: string) {
        const question = (customPrompt ?? input).trim()
        if ((!question && attachments.length === 0) || isStreaming) return

        const sentAttachments = [...attachments]
        const userMessage: ChatMessage = {
            id: createId(),
            role: 'user',
            content: question || 'Analyze attached site media',
            createdAt: new Date().toISOString(),
            attachments: sentAttachments,
        }

        const assistantId = createId()
        setMessages(prev => [
            ...prev,
            userMessage,
            {
                id: assistantId,
                role: 'assistant',
                content: '',
                createdAt: new Date().toISOString(),
            },
        ])

        if (!customPrompt) setInput('')
        setAttachments([])
        setIsStreaming(true)

        try {
            const token = getStoredAccessToken()

            let handled = false
            if (token) {
                try {
                    if (!backendSessionId.current) {
                        const siteUuid =
                            currentUser.siteId &&
                            /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
                                currentUser.siteId,
                            )
                                ? currentUser.siteId
                                : undefined
                        const session = await createChatSessionApi(
                            'Field Supervisor Assistant',
                            siteUuid,
                        )
                        backendSessionId.current = session.id
                    }

                    const uploadedMeta: Array<{
                        id?: string
                        name: string
                        type: string
                        size?: number
                        preview_url?: string
                        storage_path?: string
                    }> = []

                    for (const att of sentAttachments) {
                        if (att.file) {
                            try {
                                const uploaded = await uploadChatAttachmentApi(
                                    att.file,
                                    backendSessionId.current || undefined,
                                )
                                uploadedMeta.push({
                                    id: uploaded.id,
                                    name: uploaded.name,
                                    type: uploaded.type,
                                    size: uploaded.size,
                                    preview_url: uploaded.download_url,
                                    storage_path: uploaded.path,
                                })
                            } catch {
                                uploadedMeta.push({
                                    name: att.name,
                                    type: att.type || 'doc',
                                    size: att.size,
                                })
                            }
                        }
                    }

                    const primaryMediaId = uploadedMeta.find(a => a.id)?.id

                    let result: Awaited<ReturnType<typeof sendChatMessageApi>>
                    try {
                        result = await sendChatMessageStreamApi(
                            backendSessionId.current,
                            question || 'Review attached site media files',
                            primaryMediaId,
                            uploadedMeta,
                            {
                                onEvent: evt => {
                                    if (evt.type === 'route') {
                                        setMessages(prev =>
                                            prev.map(m =>
                                                m.id === assistantId ? { ...m, route: evt.route } : m,
                                            ),
                                        )
                                    } else if (evt.type === 'tool') {
                                        const stepNo = evt.step || 1
                                        setMessages(prev =>
                                            prev.map(m => {
                                                if (m.id !== assistantId) return m
                                                const prevSteps = m.liveToolSteps || []
                                                const idx = prevSteps.findIndex(
                                                    s => s.step === stepNo && s.tool === evt.tool,
                                                )
                                                const updatedStep = {
                                                    step: stepNo,
                                                    tool: evt.tool,
                                                    phase: evt.phase,
                                                    label:
                                                        evt.label ||
                                                        (evt.phase === 'complete'
                                                            ? `Completed ${evt.tool}`
                                                            : `Running ${evt.tool}...`),
                                                    status: evt.status,
                                                    latencyMs: evt.latency_ms,
                                                }
                                                const nextSteps =
                                                    idx >= 0
                                                        ? prevSteps.map((s, i) => (i === idx ? updatedStep : s))
                                                        : [...prevSteps, updatedStep]
                                                return { ...m, liveToolSteps: nextSteps }
                                            }),
                                        )
                                    } else if (evt.type === 'token') {
                                        setMessages(prev =>
                                            prev.map(m =>
                                                m.id === assistantId
                                                    ? { ...m, content: `${m.content || ''}${evt.text}` }
                                                    : m,
                                            ),
                                        )
                                    }
                                },
                            },
                        )
                    } catch (streamErr: any) {
                        if (streamErr?.status === 404 || streamErr?.status === 405) {
                            result = await sendChatMessageApi(
                                backendSessionId.current,
                                question || 'Review attached site media files',
                                primaryMediaId,
                                uploadedMeta,
                            )
                        } else {
                            throw streamErr
                        }
                    }

                    if (result?.assistant_message) {
                        const rawCitations =
                            result.citations || result.assistant_message.citations || []
                        const mappedCitations: ChatCitation[] = rawCitations.map(
                            (c: any, idx: number) => ({
                                id: `field-cite-${idx}`,
                                title: c.clause || c.title || 'Policy Standard',
                                source: c.source_file
                                    ? `${c.source_file}${c.page ? ` · Page ${c.page}` : ''}`
                                    : 'Safety Policy Manual',
                                excerpt: c.excerpt || '',
                            }),
                        )

                        const violationSnapshots = mapViolationSnapshots(
                            result.assistant_message.attachment_metadata,
                        )

                        setMessages(prev =>
                            prev.map(m =>
                                m.id === assistantId
                                    ? {
                                          ...m,
                                          content: result.assistant_message.content,
                                          citations: mappedCitations,
                                          violationSnapshots,
                                          auditRunId: result.audit_run_id,
                                          route: result.route,
                                          totalTokens: result.total_tokens,
                                          estimatedCostUsd: result.estimated_cost_usd,
                                          latencyMs: result.latency_ms,
                                          toolsCalled: result.tools_called,
                                          traceId: result.trace_id,
                                          traceSpans: result.trace_spans,
                                          isStreamingMessage: false,
                                      }
                                    : m,
                            ),
                        )
                        handled = true
                    }
                } catch (err) {
                    log.warn('Field Agent chat API error:', err)
                }
            }

            if (!handled) {
                setMessages(prev =>
                    prev.map(m =>
                        m.id === assistantId
                            ? {
                                  ...m,
                                  content: token
                                      ? 'Live AI Agent backend is currently unreachable. Please make sure the FastAPI backend is running, or open Intelligence Chat for full session diagnostics.'
                                      : 'Authentication required. Please sign in again to use the AI agent.',
                              }
                            : m,
                    ),
                )
            }
        } finally {
            setIsStreaming(false)
        }
    }

    return (
        <>
            {/* Floating AI Agent Chatbot Launcher */}
            {!isOpen && (
                <button
                    type="button"
                    onClick={() => setIsOpen(true)}
                    aria-label="Open Field AI Agent Chatbot"
                    className="fixed bottom-6 right-6 z-40 flex items-center gap-2.5 rounded-full bg-gradient-to-r from-[#0b3b2e] via-emerald-700 to-teal-600 px-5 py-3.5 text-sm font-semibold text-white shadow-xl shadow-emerald-950/30 ring-2 ring-emerald-400/40 transition hover:scale-[1.03] hover:shadow-2xl active:scale-95 max-sm:h-14 max-sm:w-14 max-sm:justify-center max-sm:p-0"
                >
                    <span className="relative flex h-2.5 w-2.5 shrink-0">
                        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-300 opacity-75" />
                        <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-300" />
                    </span>
                    <Bot size={19} className="shrink-0" />
                    <span className="max-sm:hidden">Ask SiteSense AI Agent</span>
                </button>
            )}

            {/* Slide-Over AI Agent Chatbot Drawer */}
            {isOpen && (
                <div
                    role="dialog"
                    aria-label="SiteSense AI Agent Chatbot"
                    className="fixed bottom-5 right-5 z-50 flex h-[580px] max-h-[82vh] w-[calc(100vw-2.5rem)] max-w-[430px] flex-col overflow-hidden rounded-2xl border border-emerald-200 bg-white shadow-2xl shadow-slate-900/20"
                >
                    {/* Header */}
                    <div className="flex items-center justify-between bg-gradient-to-r from-[#0b3b2e] to-emerald-700 px-4 py-3.5 text-white">
                        <div className="flex items-center gap-2.5">
                            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-white/15 text-emerald-200">
                                <Bot size={20} />
                            </div>
                            <div>
                                <h3 className="text-sm font-bold leading-tight">
                                    SiteSense AI Agent
                                </h3>
                            </div>
                        </div>

                        <div className="flex items-center gap-1">
                            <button
                                type="button"
                                onClick={onOpenFullChat}
                                title="Open Full Intelligence Chat"
                                className="inline-flex items-center gap-1 rounded-lg bg-white/15 px-2.5 py-1.5 text-[11px] font-semibold text-white transition hover:bg-white/25"
                            >
                                <Maximize2 size={12} />
                                Full View
                            </button>
                            <button
                                type="button"
                                aria-label="Close AI Agent Chatbot"
                                onClick={() => setIsOpen(false)}
                                className="rounded-lg p-1.5 text-emerald-100 transition hover:bg-white/15 hover:text-white"
                            >
                                <X size={17} />
                            </button>
                        </div>
                    </div>

                    {/* Quick Prompts */}
                    <div className="flex gap-1.5 overflow-x-auto border-b border-slate-100 bg-slate-50/80 px-3 py-2">
                        {QUICK_PROMPTS.map(prompt => (
                            <button
                                key={prompt}
                                type="button"
                                onClick={() => void handleSend(prompt)}
                                disabled={isStreaming}
                                className="shrink-0 rounded-full border border-emerald-200 bg-white px-2.5 py-1 text-[11px] font-medium text-emerald-800 transition hover:bg-emerald-50 disabled:opacity-50"
                            >
                                {prompt}
                            </button>
                        ))}
                    </div>

                    {/* Messages */}
                    <div className="flex-1 space-y-3.5 overflow-y-auto p-4">
                        {messages.map(msg => (
                            <div
                                key={msg.id}
                                className={`flex gap-2.5 ${
                                    msg.role === 'user' ? 'flex-row-reverse' : ''
                                }`}
                            >
                                <div
                                    className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${
                                        msg.role === 'assistant'
                                            ? 'bg-emerald-50 text-emerald-700'
                                            : 'bg-slate-100 text-slate-600'
                                    }`}
                                >
                                    {msg.role === 'assistant' ? (
                                        <Bot size={15} />
                                    ) : (
                                        <User size={15} />
                                    )}
                                </div>

                                <div
                                    className={`max-w-[82%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                                        msg.role === 'assistant'
                                            ? 'border border-slate-200 bg-slate-50/70 text-slate-800'
                                            : 'bg-emerald-600 text-white'
                                    }`}
                                >
                                    <p className="whitespace-pre-wrap">{msg.content}</p>

                                    {msg.attachments && msg.attachments.length > 0 && (
                                        <div className="mt-2 flex flex-wrap gap-1.5">
                                            {msg.attachments.map(att =>
                                                att.type === 'image' && att.previewUrl ? (
                                                    <img
                                                        key={att.id}
                                                        src={att.previewUrl}
                                                        alt={att.name}
                                                        className="h-14 w-14 rounded-lg border border-white/30 object-cover"
                                                    />
                                                ) : (
                                                    <span
                                                        key={att.id}
                                                        className="rounded-md bg-black/20 px-2 py-0.5 text-[10px] font-medium"
                                                    >
                                                        {att.name}
                                                    </span>
                                                ),
                                            )}
                                        </div>
                                    )}

                                    {msg.role === 'assistant' &&
                                        !msg.isStreamingMessage &&
                                        Boolean(msg.content) &&
                                        (msg.auditRunId || (msg.toolsCalled && msg.toolsCalled.length > 0)) && (
                                            <AgentTracePanel message={msg} />
                                        )}

                                    {msg.violationSnapshots && msg.violationSnapshots.length > 0 && (
                                        <ViolationSnapshotsGallery
                                            snapshots={msg.violationSnapshots}
                                            compact
                                        />
                                    )}

                                    {msg.citations && msg.citations.length > 0 && (
                                        <div className="mt-2.5 space-y-1.5 border-t border-slate-200 pt-2">
                                            <div className="flex flex-wrap gap-1.5">
                                                {msg.citations.slice(0, 3).map(cite => (
                                                    <button
                                                        key={cite.id}
                                                        type="button"
                                                        onClick={() =>
                                                            setActiveCite(prev =>
                                                                prev?.id === cite.id ? null : cite,
                                                            )
                                                        }
                                                        className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 hover:bg-emerald-100"
                                                    >
                                                        <BookOpen size={10} />
                                                        {cite.title}
                                                    </button>
                                                ))}
                                            </div>
                                            {activeCite &&
                                                msg.citations.some(c => c.id === activeCite.id) && (
                                                    <div className="rounded-lg border border-emerald-200 bg-white p-2 text-[10px] text-slate-700">
                                                        <p className="font-semibold text-emerald-900">
                                                            {activeCite.source}
                                                        </p>
                                                        <p className="mt-0.5 italic">
                                                            "{activeCite.excerpt || 'Policy requirement cited.'}"
                                                        </p>
                                                    </div>
                                                )}
                                        </div>
                                    )}
                                </div>
                            </div>
                        ))}

                        {isStreaming && (
                            <div className="flex items-center gap-2 text-xs font-medium text-emerald-700">
                                <LoaderCircle size={14} className="animate-spin" />
                                SiteSense AI Agent is reasoning...
                            </div>
                        )}
                        <div ref={bottomRef} />
                    </div>

                    {/* Composer */}
                    <div className="border-t border-slate-200 bg-white p-3">
                        {attachments.length > 0 && (
                            <div className="mb-2 flex flex-wrap gap-1.5">
                                {attachments.map(att => (
                                    <span
                                        key={att.id}
                                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] text-slate-700"
                                    >
                                        {att.name}
                                        <button
                                            type="button"
                                            onClick={() =>
                                                setAttachments(prev =>
                                                    prev.filter(x => x.id !== att.id),
                                                )
                                            }
                                            className="text-slate-400 hover:text-red-500"
                                        >
                                            <X size={11} />
                                        </button>
                                    </span>
                                ))}
                            </div>
                        )}

                        <div className="flex items-end gap-2">
                            <input
                                ref={fileInputRef}
                                type="file"
                                multiple
                                accept="image/*,video/*,application/pdf,.xlsx,.xls,.csv"
                                className="hidden"
                                onChange={e => {
                                    handlePickFiles(e.target.files)
                                    e.currentTarget.value = ''
                                }}
                            />
                            <button
                                type="button"
                                onClick={() => fileInputRef.current?.click()}
                                disabled={isStreaming || attachments.length >= 4}
                                title="Attach image, video, PDF, or Excel"
                                className="rounded-xl border border-slate-200 p-2.5 text-slate-600 transition hover:bg-slate-50 disabled:opacity-50"
                            >
                                <Paperclip size={16} />
                            </button>

                            <textarea
                                rows={1}
                                value={input}
                                onChange={e => setInput(e.target.value)}
                                onKeyDown={e => {
                                    if (e.key === 'Enter' && !e.shiftKey) {
                                        e.preventDefault()
                                        void handleSend()
                                    }
                                }}
                                placeholder="Ask AI Agent about PPE, zones, or media..."
                                disabled={isStreaming}
                                className="max-h-24 flex-1 resize-none rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-800 outline-none focus:border-emerald-500 focus:bg-white"
                            />

                            <button
                                type="button"
                                onClick={() => void handleSend()}
                                disabled={
                                    isStreaming || (!input.trim() && attachments.length === 0)
                                }
                                aria-label="Send message to AI Agent"
                                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-emerald-600 text-white transition hover:bg-emerald-700 disabled:opacity-50"
                            >
                                <Send size={15} />
                            </button>
                        </div>

                        <div className="mt-2 flex items-center justify-between text-[11px] text-slate-400">
                            <span>Supports images, video, PDF & Excel</span>
                            <button
                                type="button"
                                onClick={onOpenFullChat}
                                className="inline-flex items-center gap-1 font-semibold text-emerald-700 hover:text-emerald-800"
                            >
                                <MessageSquare size={11} />
                                Open Full Intelligence Chat
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </>
    )
}
