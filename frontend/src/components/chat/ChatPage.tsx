import { useEffect, useRef, useState } from 'react'
import {
    Activity,
    BookOpen,
    Camera,
    Check,
    CheckCircle2,
    Copy,
    ExternalLink,
    FileSpreadsheet,
    FileText,
    Film,
    History,
    LoaderCircle,
    Maximize2,
    MessageSquare,
    PanelLeftOpen,
    Paperclip,
    Pencil,
    Plus,
    RefreshCw,
    RotateCcw,
    Send,
    ShieldAlert,
    ShieldCheck,
    Sparkles,
    Trash2,
    User,
    X,
} from 'lucide-react'

import {
    API_BASE_URL,
    ApiException,
    createChatSessionApi,
    listChatSessionsApi,
    getChatMessagesApi,
    deleteChatSessionApi,
    sendChatMessageApi,
    sendChatMessageStreamApi,
    uploadChatAttachmentApi,
    getStoredAccessToken,
    getPoliciesApi,
    approveTicketApi,
    rejectTicketApi,
    type ChatMessageDto,
    type ChatSessionSummary,
} from '../../api/client'
import type {
    AttachmentType,
    ChatAttachment,
    ChatCitation,
    ChatMessage,
    ChatTicketMeta,
} from '../../chat/types'
import type { DemoUser } from '../../data/users'
import { formatStandardDateTime } from '../../data/platformSettings'
import ViolationSnapshotsGallery, {
    mapViolationSnapshots,
} from './ViolationSnapshotsGallery'
import ImageLightboxModal, {
    type LightboxImage,
    type LightboxMediaType,
} from '../common/ImageLightboxModal'
import ScreenState from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'
import AgentTraceViewer from './AgentTraceViewer'

function toLightboxMediaType(type?: AttachmentType): LightboxMediaType {
    if (type === 'video') return 'video'
    if (type === 'pdf') return 'pdf'
    if (type === 'excel') return 'excel'
    if (type === 'doc') return 'doc'
    return 'image'
}

function buildChatLightboxGallery(
    list: ChatAttachment[],
    overrideId?: string,
    overrideUrl?: string,
): LightboxImage[] {
    return list.map(att => ({
        url: att.id === overrideId && overrideUrl ? overrideUrl : att.previewUrl || '',
        name: att.name,
        subtitle: att.size ? `${(att.size / 1024).toFixed(1)} KB` : 'Attached file',
        mediaType: toLightboxMediaType(att.type),
    }))
}

function createId() {
    return globalThis.crypto?.randomUUID?.() ??
        `${Date.now()}-${Math.random()}`
}

function detectFileType(file: File): AttachmentType {
    const ext = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
    if (file.type.startsWith('image/') || /\.(jpe?g|png|webp|bmp|tiff)$/i.test(ext)) {
        return 'image'
    }
    if (file.type.startsWith('video/') || /\.(mp4|mov|avi|webm|mkv)$/i.test(ext)) {
        return 'video'
    }
    if (file.type === 'application/pdf' || ext === '.pdf') {
        return 'pdf'
    }
    if (
        /\.(xlsx?|xlsm|csv|tsv)$/i.test(ext) ||
        file.type.includes('spreadsheet') ||
        file.type.includes('excel') ||
        file.type === 'text/csv' ||
        file.type === 'text/tab-separated-values'
    ) {
        return 'excel'
    }
    return 'doc'
}

function parseCitationInfo(rawTitle: string, rawSource: string, rawExcerpt: string) {
    const combined = `${rawTitle} ${rawSource}`
    const codeMatch = combined.match(/\b(WHP-\d{3}|SHB-\d{2}|Clause\s+[A-Z0-9.]+)\b/i)
    const code = codeMatch ? codeMatch[1].toUpperCase() : 'WHP'

    const pageMatch = rawSource.match(/p(?:age|\.)\s*(\d+)/i) || rawTitle.match(/p(?:age|\.)\s*(\d+)/i)
    const pageStr = pageMatch ? `Page ${pageMatch[1]}` : 'General Standard'

    let clean = rawSource.replace(/\.pdf$/i, '').replace(/·.*$/, '').trim()
    clean = clean.replace(/^[A-Z0-9_-]+[_\s-]+/, '')
    clean = clean.replace(/_/g, ' ')
    if (!clean || clean.length < 3) {
        clean = rawTitle.replace(/^Policy Reference:\s*/i, '').replace(/_/g, ' ')
    }

    return {
        code,
        cleanTitle: clean.length > 55 ? `${clean.slice(0, 52)}...` : clean,
        pageStr,
        excerpt: rawExcerpt
    }
}

function renderInlineFormatting(text: string) {
    if (!text) return null

    // Strip stray bullet asterisks at start or orphan asterisks inside sentences
    const cleanText = text
        .replace(/^\s*([*\-•])\s+/, '')
        .replace(/\s+\*\s+/g, ' — ')

    const tokens = cleanText.split(/(\[[^\]]+\]\((?:https?:\/\/[^\s)]+|\/[^\s)]+)\)|\*\*[^*]+\*\*|https?:\/\/[^\s)]+|\[[A-Z0-9\s,\-.]+\]|\b\d+(?:\.\d+)?\s*(?:m(?:eters?)?|ft|feet|%|cm)\b)/g)

    return tokens.map((token, idx) => {
        if (!token) return null

        // Markdown link: [label](url)
        const mdLinkMatch = token.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+|\/[^\s)]+)\)$/)
        if (mdLinkMatch) {
            const label = mdLinkMatch[1]
            const rawUrl = mdLinkMatch[2]
            const base = API_BASE_URL.replace(/\/api\/v1\/?$/, '')
            const href = rawUrl.startsWith('/') ? `${base}${rawUrl}` : rawUrl
            return (
                <a
                    key={idx}
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1 font-semibold text-blue-700 underline decoration-blue-400 underline-offset-2 hover:text-blue-900"
                >
                    {label}
                </a>
            )
        }

        // Bare URL: http://... or https://...
        if (/^https?:\/\/[^\s)]+$/.test(token)) {
            return (
                <a
                    key={idx}
                    href={token}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="font-semibold text-blue-700 underline decoration-blue-400 underline-offset-2 hover:text-blue-900 break-all"
                >
                    {token}
                </a>
            )
        }

        // Bold text: **content**
        if (token.startsWith('**') && token.endsWith('**') && token.length >= 4) {
            return (
                <strong key={idx} className="font-bold text-slate-950">
                    {token.slice(2, -2).replace(/\*/g, '')}
                </strong>
            )
        }

        // Citation badge: [WHP-004, Page 2]
        if (token.startsWith('[') && token.endsWith(']') && token.length <= 40) {
            return (
                <span
                    key={idx}
                    className="inline-flex items-center gap-1 px-2 py-0.5 mx-1 rounded-md text-[11px] font-bold bg-blue-100 text-blue-900 border border-blue-300 shadow-2xs"
                >
                    <BookOpen size={10} className="text-blue-700" />
                    {token.slice(1, -1)}
                </span>
            )
        }

        // Metric measurements: e.g. 1.2m, 2.1m, 4ft, 7ft
        if (/^\d+(?:\.\d+)?\s*(?:m(?:eters?)?|ft|feet|%|cm)$/i.test(token.trim())) {
            return (
                <span
                    key={idx}
                    className="inline-flex items-center px-1.5 py-0.5 mx-0.5 rounded text-xs font-extrabold bg-emerald-100 text-emerald-950 border border-emerald-300 shadow-2xs"
                >
                    {token.trim()}
                </span>
            )
        }

        // Clean out any leftover stray asterisks so they never render as raw code symbols
        const prose = token.replace(/\*/g, '')
        return prose
    })
}

function FormattedMessage({ content }: { content: string }) {
    if (!content) return null

    // Remove any demo count noise and normalize malformed headers or inline bullet points
    let text = content
        .replace(/^\s*\d+\s+demo source references.*$/gim, '')
        .trim()

    // 1. Normalize headings even if asterisks are malformed, inline, or unspaced
    const sectionKeywords = [
        'EXECUTIVE SUMMARY',
        'EVIDENCE ANALYSIS',
        'POLICY CITATIONS?',
        'POLICY CITATIONS',
        'RECOMMENDATIONS?',
        'RECOMMENDATION',
        'FINAL DETERMINATION',
        'DETECTION SUMMARY',
        'POLICY VIOLATIONS?',
        'AUDIT LOG TABLE',
        'KEY OBSERVATIONS',
    ]
    for (const kw of sectionKeywords) {
        const re = new RegExp(`(?:^|\\n|\\.\\s+)(?:\\*{1,3}|#{1,4}\\s*)?(${kw})(?:\\*{1,3}|:)?(?:\\s*[*•\\-]\\s*|\\s{2,}|\\s*\\n|\\s*$)`, 'gi')
        text = text.replace(re, (_, match) => `\n\n### ${match.trim()}\n\n* `)
    }

    // 2. Safely separate prefix text before a table on the same line (only if line doesn't start with pipe)
    text = text.split('\n').map(line => {
        const trimmedLine = line.trim()
        if (!trimmedLine.startsWith('|') && trimmedLine.includes('|') && trimmedLine.endsWith('|')) {
            const idx = trimmedLine.indexOf('|')
            return trimmedLine.slice(0, idx).trim() + '\n\n' + trimmedLine.slice(idx).trim()
        }
        return line
    }).join('\n')

    // 3. Ensure markdown table rows on a single line (separated by | |) are split into proper newlines
    text = text.replace(/\|\s*\|\s*/g, '|\n|')

    // 4. Safely isolate table blocks with empty lines before and after so they form standalone paragraphs
    const rawLines = text.split('\n')
    const isolatedLines: string[] = []
    let inTable = false
    for (const line of rawLines) {
        const st = line.trim()
        const isTblLine = st.startsWith('|') && st.endsWith('|')
        if (isTblLine && !inTable) {
            isolatedLines.push('')
            inTable = true
        } else if (!isTblLine && inTable && st) {
            isolatedLines.push('')
            inTable = false
        }
        isolatedLines.push(line)
    }
    text = isolatedLines.join('\n')

    // 5. Ensure inline bullet dashes (e.g. "observation. - **ITEM**") are split onto clean new lines
    text = text.replace(/([.!?])\s+-\s+\*\*([^*]+)\*\*/g, '$1\n\n* **$2**')
    text = text.replace(/([.!?])\s+-\s+/g, '$1\n\n* ')
    text = text.replace(/(KEY OBSERVATIONS|OBSERVATIONS|SUMMARY|FINDINGS):\s*-\s*/gi, '### $1\n\n* ')

    const rawParagraphs = text.split(/\n\s*\n/)

    return (
        <div className="space-y-4 text-sm leading-relaxed text-slate-800">
            {rawParagraphs.map((para, pIdx) => {
                const trimmed = para.trim()
                if (!trimmed) return null

                // Case 1: Executive Heading (### Title, ## Title, or **Header**)
                // Must be a genuine short heading (< 70 chars, no sentence periods, no markdown links)
                const isHeading =
                    (trimmed.startsWith('###') || trimmed.startsWith('##'))
                        ? !trimmed.includes('\n') && trimmed.length < 70 && !trimmed.includes('. ')
                        : (trimmed.startsWith('**') && trimmed.endsWith('**') && !trimmed.slice(2, -2).includes('\n') && trimmed.length < 70 && !trimmed.includes('. '))

                if (isHeading) {
                    const cleanTitle = trimmed
                        .replace(/^#+\s*/, '')
                        .replace(/^\*\*|\*\*$/g, '')
                        .replace(/\*/g, '')
                        .trim()
                    const isCitationSection = /citation|policy|clause/i.test(cleanTitle)

                    return (
                        <div key={pIdx} className="pt-2 pb-1 first:pt-0">
                            <div className="flex items-center gap-2.5">
                                <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-md ${isCitationSection ? 'bg-amber-100 text-amber-800' : 'bg-blue-600 text-white'}`}>
                                    {isCitationSection ? <BookOpen size={12} /> : <ShieldCheck size={13} />}
                                </span>
                                <h3 className="text-sm font-bold uppercase tracking-wider text-slate-900">
                                    {cleanTitle}
                                </h3>
                            </div>
                            <div className={`mt-1.5 h-0.5 w-full rounded-full ${isCitationSection ? 'bg-amber-200' : 'bg-blue-200'}`} />
                        </div>
                    )
                }

                // Split paragraph into lines to detect lists or citations
                const lines = trimmed.split('\n')

                // Case 2: Numbered compliance steps (e.g. 1. **Title**: ... 2. ...)
                const isNumberedList = lines.some(l => /^\s*\d+\.\s+/.test(l))
                if (isNumberedList) {
                    return (
                        <div key={pIdx} className="space-y-2.5">
                            {lines.map((line, lIdx) => {
                                const clean = line.trim()
                                if (!clean) return null

                                const numMatch = clean.match(/^(\d+)\.\s+(.*)$/)
                                if (numMatch) {
                                    const [, num, rest] = numMatch
                                    const keyMatch = rest.match(/^\*\*([^*]+)\*\*:?(.*)$/)
                                    if (keyMatch) {
                                        const [, key, val] = keyMatch
                                        return (
                                            <div
                                                key={lIdx}
                                                className="flex items-start gap-3 rounded-xl border border-slate-200/90 bg-slate-50/70 p-3 shadow-2xs hover:bg-slate-50 transition"
                                            >
                                                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-blue-600 text-[11px] font-bold text-white mt-0.5">
                                                    {num}
                                                </span>
                                                <div className="min-w-0 flex-1">
                                                    <span className="font-bold text-slate-950 text-xs uppercase tracking-wide bg-blue-100 text-blue-900 px-2 py-0.5 rounded mr-2">
                                                        {key.trim()}
                                                    </span>
                                                    <span className="text-slate-800 text-xs sm:text-sm leading-relaxed">
                                                        {renderInlineFormatting(val.trim())}
                                                    </span>
                                                </div>
                                            </div>
                                        )
                                    }

                                    return (
                                        <div
                                            key={lIdx}
                                            className="flex items-start gap-3 rounded-xl border border-slate-200/90 bg-slate-50/70 p-3 shadow-2xs"
                                        >
                                            <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-blue-600 text-[11px] font-bold text-white mt-0.5">
                                                {num}
                                            </span>
                                            <div className="min-w-0 flex-1 text-slate-800 text-xs sm:text-sm leading-relaxed">
                                                {renderInlineFormatting(rest)}
                                            </div>
                                        </div>
                                    )
                                }

                                const subBullet = clean.replace(/^\s*([*\-•]|\d+\.)\s+/, '')
                                return (
                                    <div key={lIdx} className="ml-8 flex items-start gap-2 text-xs text-slate-600">
                                        <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-blue-400" />
                                        <span>{renderInlineFormatting(subBullet)}</span>
                                    </div>
                                )
                            })}
                        </div>
                    )
                }

                // Case 3: Paragraph contains bullet items (e.g. policy citations or rules)
                const bulletLines = lines.filter(l => /^\s*([*\-•])\s+/.test(l))
                const introLines = lines.filter(l => !/^\s*([*\-•])\s+/.test(l) && l.trim() !== '')

                if (bulletLines.length > 0) {
                    return (
                        <div key={pIdx} className="space-y-3">
                            {introLines.length > 0 && (
                                <p className="text-slate-700 text-xs sm:text-sm font-medium leading-relaxed">
                                    {renderInlineFormatting(introLines.join(' '))}
                                </p>
                            )}
                            <div className="grid grid-cols-1 gap-2.5">
                                {bulletLines.map((line, bIdx) => {
                                    const clean = line.replace(/^\s*([*\-•])\s+/, '').trim()
                                    if (!clean) return null

                                    const keyMatch = clean.match(/^\*\*([^*]+)\*\*:?(.*)$/)
                                    if (keyMatch) {
                                        const [, key, rest] = keyMatch
                                        const isPolicyCode = /WHP|SHB|Clause/i.test(key)
                                        return (
                                            <div
                                                key={bIdx}
                                                className={`flex items-start gap-3 rounded-xl border p-3.5 shadow-2xs transition ${
                                                    isPolicyCode
                                                        ? 'border-amber-200/90 bg-amber-50/40 hover:bg-amber-50/70'
                                                        : 'border-slate-200/90 bg-slate-50/70 hover:bg-slate-50'
                                                }`}
                                            >
                                                <span className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full ${isPolicyCode ? 'bg-amber-500 text-white' : 'bg-blue-600 text-white'}`}>
                                                    {isPolicyCode ? <BookOpen size={9} /> : <CheckCircle2 size={10} />}
                                                </span>
                                                <div className="min-w-0 flex-1">
                                                    <span className={`inline-block font-bold text-xs uppercase tracking-wide px-2 py-0.5 rounded mr-2 ${
                                                        isPolicyCode
                                                            ? 'bg-amber-100 text-amber-900 border border-amber-300'
                                                            : 'bg-blue-100 text-blue-900 border border-blue-200'
                                                    }`}>
                                                        {key.trim()}
                                                    </span>
                                                    <span className="text-slate-800 text-xs sm:text-sm leading-relaxed">
                                                        {renderInlineFormatting(rest.trim())}
                                                    </span>
                                                </div>
                                            </div>
                                        )
                                    }

                                    return (
                                        <div key={bIdx} className="flex items-start gap-2.5 pl-1 text-slate-700 text-xs sm:text-sm">
                                            <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-blue-500" />
                                            <span className="flex-1">{renderInlineFormatting(clean)}</span>
                                        </div>
                                    )
                                })}
                            </div>
                        </div>
                    )
                }

                // Case 4: Markdown Table
                const tableLines = lines.filter(l => l.trim().startsWith('|') && l.trim().endsWith('|'))
                const hasSeparator = lines.some(l => /^[|\s\-:]+$/.test(l.trim()))
                const isTable = tableLines.length >= 2 || (tableLines.length >= 1 && hasSeparator)

                if (isTable) {
                    const nonTableLines = lines.filter(l => !l.trim().startsWith('|') || !l.trim().endsWith('|')).filter(l => l.trim())
                    const headerLine = tableLines.find(l => !/^[|\s\-:]+$/.test(l.trim())) || tableLines[0]
                    const headerIdx = tableLines.indexOf(headerLine)
                    const dataLines = tableLines.slice(headerIdx + 1).filter(l => !/^[|\s\-:]+$/.test(l.trim()))

                    const parseCells = (row: string) => {
                        let clean = row.trim()
                        if (clean.startsWith('|')) clean = clean.slice(1)
                        if (clean.endsWith('|')) clean = clean.slice(0, -1)
                        return clean.split('|').map(c => c.trim())
                    }
                    const headers = parseCells(headerLine)

                    return (
                        <div key={pIdx} className="space-y-2.5 my-3">
                            {nonTableLines.length > 0 && (
                                <div className="text-xs font-semibold text-slate-700 px-1">
                                    {renderInlineFormatting(nonTableLines.join(' '))}
                                </div>
                            )}
                            <div className="w-full max-w-full overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-xs">
                                <table className="w-full text-left text-xs sm:text-sm border-collapse">
                                    <thead className="bg-slate-100 text-slate-800 uppercase tracking-wider font-bold text-[11px] border-b border-slate-200">
                                        <tr>
                                            {headers.map((h, hIdx) => (
                                                <th key={hIdx} className="px-3.5 py-2.5 border-r border-slate-200 last:border-r-0 whitespace-nowrap">
                                                    {h}
                                                </th>
                                            ))}
                                        </tr>
                                    </thead>
                                    <tbody className="divide-y divide-slate-100">
                                        {dataLines.map((row, rIdx) => {
                                            const cells = parseCells(row)
                                            return (
                                                <tr key={rIdx} className="hover:bg-slate-50/70 transition even:bg-slate-50/30">
                                                    {cells.map((cell, cIdx) => {
                                                        const cleanCell = cell.replace(/\*\*/g, '').trim()
                                                        const isPass = /^(?:✅\s*)?(?:yes|compliant|pass|worn|detected)\b/i.test(cleanCell) || cleanCell === '✅'
                                                        const isFail = /^(?:❌\s*)?(?:no|violation|fail|missing|non-compliant)\b/i.test(cleanCell) || /VIOLATION/i.test(cleanCell) || cleanCell === '❌'
                                                        const isUuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(cleanCell)
                                                        const isAction = /^(?:create_user|update_user|delete_user|login|logout|raise_ticket|generate_report)$/i.test(cleanCell)
                                                        const isTimestamp = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}/.test(cleanCell) || /^\d{2}-\d{2}-\d{4}\s+\d{2}:\d{2}:\d{2}$/.test(cleanCell)

                                                        return (
                                                            <td key={cIdx} className="px-3.5 py-2.5 text-slate-700 border-r border-slate-100 last:border-r-0">
                                                                {isPass ? (
                                                                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-semibold bg-emerald-50 text-emerald-800 border border-emerald-300 shadow-2xs">
                                                                        <CheckCircle2 size={12} className="text-emerald-600 shrink-0" />
                                                                        {cleanCell.replace(/[✅✔️]/g, '').trim() || 'Compliant'}
                                                                    </span>
                                                                ) : isFail ? (
                                                                    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-semibold bg-rose-50 text-rose-800 border border-rose-300 shadow-2xs">
                                                                        <X size={12} className="text-rose-600 shrink-0" />
                                                                        {cleanCell.replace(/[❌✖️]/g, '').trim() || 'Violation'}
                                                                    </span>
                                                                ) : isAction ? (
                                                                    <span className="inline-block px-2 py-0.5 rounded bg-blue-50 text-blue-800 font-mono text-xs border border-blue-200">
                                                                        {cleanCell}
                                                                    </span>
                                                                ) : isUuid ? (
                                                                    <code className="text-[11px] font-mono bg-slate-100 text-slate-700 px-1.5 py-0.5 rounded" title={cleanCell}>
                                                                        {cleanCell.slice(0, 8)}...
                                                                    </code>
                                                                ) : isTimestamp ? (
                                                                    <span className="font-mono text-xs text-slate-600 whitespace-nowrap">
                                                                        {formatStandardDateTime(cleanCell, cleanCell)}
                                                                    </span>
                                                                ) : (
                                                                    <div className="space-y-1 font-medium text-slate-800">
                                                                        {cell
                                                                            .split(/<br\s*\/?>/gi)
                                                                            .map(part => part.trim())
                                                                            .filter(Boolean)
                                                                            .map((part, partIdx) => (
                                                                                <div key={partIdx}>
                                                                                    {renderInlineFormatting(part)}
                                                                                </div>
                                                                            ))}
                                                                    </div>
                                                                )}
                                                            </td>
                                                        )
                                                    })}
                                                </tr>
                                            )
                                        })}
                                    </tbody>
                                </table>
                            </div>
                        </div>
                    )
                }

                // Case 5: Warning / Alert Callout (e.g. NOTE: ... or WARNING: ...)
                if (/^(?:NOTE|WARNING|IMPORTANT|CAUTION|ALERT|ℹ️|⚠️):/i.test(trimmed)) {
                    return (
                        <div key={pIdx} className="rounded-xl border border-amber-300 bg-amber-50/70 p-3.5 text-xs text-amber-950 shadow-2xs flex items-start gap-2.5">
                            <span className="text-amber-600 font-bold mt-0.5">⚠️</span>
                            <div className="flex-1 leading-relaxed">
                                {renderInlineFormatting(trimmed)}
                            </div>
                        </div>
                    )
                }

                // Case 5: Executive takeaway / concluding summary
                const isSummary =
                    trimmed.toLowerCase().startsWith('these clauses') ||
                    trimmed.toLowerCase().startsWith('conclusion:') ||
                    trimmed.toLowerCase().startsWith('summary:') ||
                    trimmed.toLowerCase().startsWith('note:') ||
                    trimmed.toLowerCase().startsWith('key compliance')

                if (isSummary) {
                    return (
                        <div
                            key={pIdx}
                            className="rounded-xl border border-blue-200 bg-gradient-to-r from-blue-50/80 to-indigo-50/60 p-3.5 shadow-2xs"
                        >
                            <div className="flex items-center gap-2 mb-1.5">
                                <CheckCircle2 size={14} className="text-blue-600 shrink-0" />
                                <span className="text-[11px] font-bold uppercase tracking-wider text-blue-900">
                                    Operational Compliance Takeaway
                                </span>
                            </div>
                            <p className="text-xs sm:text-sm font-medium leading-relaxed text-slate-900">
                                {renderInlineFormatting(trimmed)}
                            </p>
                        </div>
                    )
                }

                // Case 5: Standard paragraph
                return (
                    <p key={pIdx} className="text-slate-800 text-xs sm:text-sm leading-relaxed">
                        {renderInlineFormatting(trimmed)}
                    </p>
                )
            })}
        </div>
    )
}

function mapRawCitations(rawCitations: any[]): ChatCitation[] {
    const seenKeys = new Set<string>()
    const mapped: ChatCitation[] = []

    for (const c of rawCitations) {
        const key = `${c.source_type || ''}-${c.source_id || ''}-${c.source_file || ''}-${c.page || ''}-${c.clause || ''}`
        if (!seenKeys.has(key)) {
            seenKeys.add(key)
            mapped.push({
                id: `cite-${mapped.length}`,
                title: c.clause || c.title || 'Policy Standard',
                source: c.source_file
                    ? `${c.source_file}${c.page ? ` · Page ${c.page}` : ''}`
                    : 'Warehouse Safety Policy',
                excerpt: c.excerpt || '',
                documentTitle: c.document_title || c.source_file || undefined,
                sourceFile: c.source_file || undefined,
                page: typeof c.page === 'number' ? c.page : undefined,
                sourceType: c.source_type || undefined,
                sourceId: c.source_id ? String(c.source_id) : undefined,
                fileUrl: c.file_url || undefined,
            })
        }
    }

    return mapped
}

function resolveChatAttachmentUrl(previewUrl?: string): string {
    if (!previewUrl) return ''
    if (
        previewUrl.startsWith('http://') ||
        previewUrl.startsWith('https://') ||
        previewUrl.startsWith('blob:')
    ) {
        return previewUrl
    }
    const base = API_BASE_URL.replace(/\/api\/v1\/?$/, '')
    return `${base}${previewUrl.startsWith('/') ? '' : '/'}${previewUrl}`
}

function formatRelativeSessionTime(iso?: string | null): string {
    if (!iso) return ''
    const ts = new Date(iso).getTime()
    if (Number.isNaN(ts)) return ''
    const diffMins = Math.floor((Date.now() - ts) / 60000)
    if (diffMins < 1) return 'Just now'
    if (diffMins < 60) return `${diffMins}m ago`
    const diffHours = Math.floor(diffMins / 60)
    if (diffHours < 24) return `${diffHours}h ago`
    const diffDays = Math.floor(diffHours / 24)
    if (diffDays === 1) return 'Yesterday'
    return formatStandardDateTime(iso, '')
}

function HistoryAttachmentMedia({
    attachment,
    onEnlarge,
}: {
    attachment: ChatAttachment
    onEnlarge?: (resolvedUrl: string) => void
}) {
    const [mediaUrl, setMediaUrl] = useState<string>(attachment.previewUrl || '')

    useEffect(() => {
        const raw = attachment.previewUrl || ''
        if (!raw || raw.startsWith('blob:')) {
            setMediaUrl(raw)
            return
        }

        let active = true
        let createdBlobUrl = ''
        const resolved = resolveChatAttachmentUrl(raw)
        const token = getStoredAccessToken()

        fetch(resolved, {
            headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        })
            .then(res => {
                if (!res.ok) throw new Error(`HTTP ${res.status}`)
                return res.blob()
            })
            .then(blob => {
                if (!active) return
                createdBlobUrl = URL.createObjectURL(blob)
                setMediaUrl(createdBlobUrl)
            })
            .catch(() => {
                if (active) setMediaUrl('')
            })

        return () => {
            active = false
            if (createdBlobUrl) URL.revokeObjectURL(createdBlobUrl)
        }
    }, [attachment.previewUrl])

    if (attachment.type === 'video') {
        return (
            <button
                type="button"
                onClick={() => onEnlarge?.(mediaUrl || attachment.previewUrl || '')}
                aria-label={`Enlarge ${attachment.name}`}
                title="Click to play video in 3/4 view"
                className="group relative flex h-28 w-full cursor-zoom-in items-center justify-center overflow-hidden bg-slate-900 text-left"
            >
                {mediaUrl ? (
                    <video
                        src={mediaUrl}
                        muted
                        preload="metadata"
                        className="h-full w-full object-cover opacity-80 transition duration-200 group-hover:scale-105"
                    />
                ) : (
                    <Film size={28} className="text-slate-400" />
                )}
                <span className="absolute bottom-1.5 left-1.5 flex items-center gap-1 rounded bg-black/75 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                    <Film size={11} /> Video
                </span>
                <span className="absolute right-1.5 top-1.5 rounded bg-black/60 p-1 text-white opacity-0 transition group-hover:opacity-100">
                    <Maximize2 size={12} />
                </span>
            </button>
        )
    }

    if (!mediaUrl) {
        return (
            <div className="flex h-28 w-full flex-col items-center justify-center bg-slate-900/50 text-slate-300">
                <Camera size={22} />
                <span className="mt-1 text-[10px]">Media attached</span>
            </div>
        )
    }

    return (
        <button
            type="button"
            onClick={() => onEnlarge?.(mediaUrl)}
            aria-label={`Enlarge ${attachment.name}`}
            title="Click to enlarge image"
            className="group relative block h-28 w-full cursor-zoom-in overflow-hidden text-left"
        >
            <img
                src={mediaUrl}
                alt={attachment.name}
                className="h-full w-full object-cover transition duration-200 group-hover:scale-105"
            />
            <span className="absolute right-1.5 top-1.5 rounded bg-black/60 p-1 text-white opacity-0 transition group-hover:opacity-100">
                <Maximize2 size={12} />
            </span>
        </button>
    )
}

function ChatPage({
    currentUser,
    onOpenAgentTrace: _onOpenAgentTrace,
}: {
    currentUser?: DemoUser
    onOpenAgentTrace?: () => void
}) {
    const canOpenCitedPdf = ['admin', 'super_admin', 'supervisor'].includes(
        (currentUser?.role || '').toLowerCase()
    )
    const [messages, setMessages] = useState<ChatMessage[]>([])

    const [input, setInput] = useState('')
    const [attachments, setAttachments] = useState<ChatAttachment[]>([])
    const [selectedCitation, setSelectedCitation] =
        useState<ChatCitation | null>(null)
    const [citedDocumentsPanel, setCitedDocumentsPanel] =
        useState<ChatCitation[]>([])
    const [citationPdfUrl, setCitationPdfUrl] = useState<string>('')
    const [citationPdfLoading, setCitationPdfLoading] = useState(false)
    const [citationPdfError, setCitationPdfError] = useState('')
    const [citationAccessNotice, setCitationAccessNotice] = useState('')
    const [citationFallbackText, setCitationFallbackText] = useState<string>('')
    const [lightboxState, setLightboxState] = useState<{
        images: LightboxImage[]
        index: number
    } | null>(null)
    const [isStreaming, setIsStreaming] = useState(false)
    const [attachmentError, setAttachmentError] = useState('')
    const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null)
    const [editingMessageId, setEditingMessageId] = useState<string | null>(null)
    const [editingDraft, setEditingDraft] = useState('')
    const isTestRuntime =
        Boolean((import.meta as any).env?.VITEST) ||
        (import.meta as any).env?.MODE === 'test' ||
        Boolean((globalThis as any).process?.env?.VITEST)

    const [chatSessions, setChatSessions] = useState<ChatSessionSummary[]>(() => {
        if (isTestRuntime) return []
        try {
            const cached = sessionStorage.getItem('sitesense_chat_sessions_cache')
            if (cached) {
                const parsed = JSON.parse(cached)
                if (Array.isArray(parsed)) return parsed
            }
        } catch {}
        return []
    })
    const [activeSessionId, setActiveSessionId] = useState<string | null>(null)
    const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false)
    const [traceDropdownOpen, setTraceDropdownOpen] = useState(false)
    const traceDropdownRef = useRef<HTMLDivElement | null>(null)

    useEffect(() => {
        if (!traceDropdownOpen) return
        const onPointerDown = (event: MouseEvent) => {
            const el = traceDropdownRef.current
            if (el && event.target instanceof Node && !el.contains(event.target)) {
                setTraceDropdownOpen(false)
            }
        }
        document.addEventListener('mousedown', onPointerDown)
        return () => document.removeEventListener('mousedown', onPointerDown)
    }, [traceDropdownOpen])
    const [isLoadingHistory, setIsLoadingHistory] = useState(false)
    const [historyOffline, setHistoryOffline] = useState(false)
    const [isLoadingSessionMessages, setIsLoadingSessionMessages] = useState(false)
    const [deletingSessionId, setDeletingSessionId] = useState<string | null>(null)
    const isRefreshingHistoryRef = useRef(false)
    const isDeletingSessionRef = useRef(false)
    const deletedSessionIdsRef = useRef<Set<string>>(new Set())
    const hasRestoredActiveSessionRef = useRef(false)
    const [ticketState, setTicketState] = useState<
        Record<
            string,
            {
                status: 'proposed' | 'approved' | 'rejected'
                loading: boolean
                approver?: string
                time?: string
                dispatchedTo?: string
                dispatchedToRole?: string
                error?: string
            }
        >
    >({})

    const normalizedUserRole = (currentUser?.role || '').toLowerCase()
    const canApproveTickets = ['admin', 'super_admin', 'manager', 'supervisor'].includes(
        normalizedUserRole,
    )
    const canApproveHumanReviewTickets = [
        'admin',
        'super_admin',
        'manager',
        'supervisor',
        'field',
        'employee',
    ].includes(normalizedUserRole)

    function extractTicketMeta(rawMeta: any): ChatTicketMeta | undefined {
        if (!Array.isArray(rawMeta)) return undefined
        const entry = rawMeta.find((item: any) => item && item.kind === 'ticket' && item.ticket_id)
        if (!entry) return undefined
        const rawStatus = String(entry.status || 'proposed').toLowerCase()
        const status: ChatTicketMeta['status'] =
            rawStatus === 'approved' || rawStatus === 'rejected' || rawStatus === 'resolved'
                ? rawStatus
                : 'proposed'
        return {
            ticketId: String(entry.ticket_id),
            code: String(entry.code || `TCK-${String(entry.ticket_id).slice(0, 8).toUpperCase()}`),
            title: entry.title ? String(entry.title) : undefined,
            status,
            priority: entry.priority ? String(entry.priority) : undefined,
            ticketType: entry.ticket_type === 'human_review' ? 'human_review' : 'remediation',
            approverName: entry.approver_name ? String(entry.approver_name) : undefined,
            approvedAt: entry.approved_at ? String(entry.approved_at) : undefined,
            dispatchedTo: entry.dispatched_to ? String(entry.dispatched_to) : undefined,
            dispatchedToRole: entry.dispatched_to_role ? String(entry.dispatched_to_role) : undefined,
            lowConfidenceCount:
                typeof entry.low_confidence_count === 'number' ? entry.low_confidence_count : undefined,
            minConfidence:
                typeof entry.min_confidence === 'number' ? entry.min_confidence : undefined,
            detectionSummary: entry.detection_summary ? String(entry.detection_summary) : undefined,
        }
    }

    async function handleApproveTicket(
        ticketId: string,
        ticketType: 'human_review' | 'remediation' = 'remediation',
    ) {
        const existing = ticketState[ticketId]
        if (existing?.loading || existing?.status === 'approved' || existing?.status === 'rejected') {
            return
        }
        const canAct = ticketType === 'human_review' ? canApproveHumanReviewTickets : canApproveTickets
        if (!canAct) {
            setTicketState(prev => ({
                ...prev,
                [ticketId]: {
                    status: 'proposed',
                    loading: false,
                    error:
                        ticketType === 'human_review'
                            ? 'You are not authorized to approve this human review ticket.'
                            : 'Manager or Admin role is required to approve proposed tickets.',
                },
            }))
            return
        }
        setTicketState(prev => ({ ...prev, [ticketId]: { status: 'proposed', loading: true } }))
        try {
            const notes =
                ticketType === 'human_review'
                    ? 'Approved in Intelligence Chat for Reviewer Queue human verification'
                    : 'Approved via In-Chat Approval Gate'
            const res = await approveTicketApi(ticketId, notes)
            const timeLabel = formatStandardDateTime(res?.approved_at || new Date())
            const defaultDispatched =
                ticketType === 'human_review'
                    ? 'Reviewer & Manager (Review Queue)'
                    : 'Site Safety Manager'
            setTicketState(prev => ({
                ...prev,
                [ticketId]: {
                    status: res?.status === 'rejected' ? 'rejected' : 'approved',
                    loading: false,
                    approver: res?.approver_name || currentUser?.name || 'Authorized User',
                    time: timeLabel,
                    dispatchedTo: res?.dispatched_to || defaultDispatched,
                    dispatchedToRole: res?.dispatched_to_role || undefined,
                },
            }))
        } catch (err: any) {
            console.error('Approve failed:', err)
            const msg = String(err?.message || '')
            if (err?.status === 409 || /already\s+'?(approved|rejected|resolved)'?/i.test(msg)) {
                const lockedStatus = /rejected/i.test(msg) ? 'rejected' : 'approved'
                setTicketState(prev => ({
                    ...prev,
                    [ticketId]: {
                        status: lockedStatus,
                        loading: false,
                    },
                }))
                return
            }
            setTicketState(prev => ({
                ...prev,
                [ticketId]: {
                    status: 'proposed',
                    loading: false,
                    error: err?.message || 'Approval failed. Ticket remains in proposed state.',
                },
            }))
        }
    }

    async function handleRejectTicket(
        ticketId: string,
        ticketType: 'human_review' | 'remediation' = 'remediation',
    ) {
        const existing = ticketState[ticketId]
        if (existing?.loading || existing?.status === 'approved' || existing?.status === 'rejected') {
            return
        }
        const canAct = ticketType === 'human_review' ? canApproveHumanReviewTickets : canApproveTickets
        if (!canAct) {
            setTicketState(prev => ({
                ...prev,
                [ticketId]: {
                    status: 'proposed',
                    loading: false,
                    error:
                        ticketType === 'human_review'
                            ? 'You are not authorized to reject this human review ticket.'
                            : 'Manager or Admin role is required to reject proposed tickets.',
                },
            }))
            return
        }
        setTicketState(prev => ({ ...prev, [ticketId]: { status: 'proposed', loading: true } }))
        try {
            const notes =
                ticketType === 'human_review'
                    ? 'Rejected in Intelligence Chat — not sent to Reviewer Queue'
                    : 'Rejected via In-Chat Approval Gate'
            const res = await rejectTicketApi(ticketId, notes)
            const timeLabel = formatStandardDateTime(res?.approved_at || new Date())
            setTicketState(prev => ({
                ...prev,
                [ticketId]: {
                    status: 'rejected',
                    loading: false,
                    approver: res?.approver_name || currentUser?.name || 'Authorized User',
                    time: timeLabel,
                },
            }))
        } catch (err: any) {
            console.error('Reject failed:', err)
            const msg = String(err?.message || '')
            if (err?.status === 409 || /already\s+'?(approved|rejected|resolved)'?/i.test(msg)) {
                const lockedStatus = /approved/i.test(msg) ? 'approved' : 'rejected'
                setTicketState(prev => ({
                    ...prev,
                    [ticketId]: {
                        status: lockedStatus,
                        loading: false,
                    },
                }))
                return
            }
            setTicketState(prev => ({
                ...prev,
                [ticketId]: {
                    status: 'proposed',
                    loading: false,
                    error: err?.message || 'Rejection failed. Ticket remains in proposed state.',
                },
            }))
        }
    }

    const fileInputRef = useRef<HTMLInputElement>(null)
    const cameraInputRef = useRef<HTMLInputElement>(null)
    const bottomRef = useRef<HTMLDivElement>(null)
    const objectUrls = useRef(new Set<string>())
    const backendSessionId = useRef<string | null>(null)

    useEffect(() => {
        bottomRef.current?.scrollIntoView?.({ behavior: 'smooth' })
    }, [messages])

    // Hydrate terminal ticket states (approved/rejected/resolved) from loaded messages so
    // already-decided tickets remain locked and non-clickable across reloads and session switches.
    useEffect(() => {
        const updates: Record<
            string,
            {
                status: 'proposed' | 'approved' | 'rejected'
                loading: boolean
                approver?: string
                time?: string
                dispatchedTo?: string
                dispatchedToRole?: string
            }
        > = {}
        for (const msg of messages) {
            const tm = msg.ticketMeta
            if (tm && (tm.status === 'approved' || tm.status === 'rejected' || tm.status === 'resolved')) {
                updates[tm.ticketId] = {
                    status: tm.status === 'rejected' ? 'rejected' : 'approved',
                    loading: false,
                    approver: tm.approverName,
                    time: tm.approvedAt ? formatStandardDateTime(tm.approvedAt) : undefined,
                    dispatchedTo: tm.dispatchedTo,
                    dispatchedToRole: tm.dispatchedToRole,
                }
            }
            for (const tc of msg.toolsCalled || []) {
                if ((tc?.tool === 'raise_ticket' || tc?.name === 'raise_ticket') && tc?.result?.ticket_id) {
                    const tid = String(tc.result.ticket_id)
                    const st = String(tc.result.status || '').toLowerCase()
                    if (st === 'approved' || st === 'rejected' || st === 'resolved') {
                        updates[tid] = {
                            status: st === 'rejected' ? 'rejected' : 'approved',
                            loading: false,
                            approver: tc.result.approver_name ? String(tc.result.approver_name) : undefined,
                            time: tc.result.approved_at ? formatStandardDateTime(tc.result.approved_at) : undefined,
                            dispatchedTo: tc.result.dispatched_to ? String(tc.result.dispatched_to) : undefined,
                            dispatchedToRole: tc.result.dispatched_to_role ? String(tc.result.dispatched_to_role) : undefined,
                        }
                    }
                }
            }
        }
        const updateKeys = Object.keys(updates)
        if (updateKeys.length === 0) return
        setTicketState(prev => {
            let changed = false
            const next = { ...prev }
            for (const tid of updateKeys) {
                const cur = prev[tid]
                const incoming = updates[tid]
                if (!cur || cur.status === 'proposed') {
                    next[tid] = incoming
                    changed = true
                }
            }
            return changed ? next : prev
        })
    }, [messages])

    useEffect(() => {
        if (!selectedCitation || !canOpenCitedPdf) {
            setCitationPdfUrl('')
            setCitationPdfError('')
            setCitationFallbackText('')
            setCitationPdfLoading(false)
            return
        }

        let active = true
        let createdUrl = ''

        async function loadCitationPdf(citation: ChatCitation) {
            setCitationPdfLoading(true)
            setCitationPdfError('')
            setCitationFallbackText('')
            setCitationPdfUrl('')

            const token = getStoredAccessToken()
            const headers = token ? { Authorization: `Bearer ${token}` } : undefined
            const apiBase = API_BASE_URL.replace(/\/api\/v1\/?$/, '')

            let fileUrl = citation.fileUrl ? resolveChatAttachmentUrl(citation.fileUrl) : ''
            let resolvedPolicyId = citation.sourceType !== 'document' ? citation.sourceId : undefined
            let resolvedDocId = citation.sourceType === 'document' ? citation.sourceId : undefined

            if (!fileUrl && resolvedDocId) {
                fileUrl = `${apiBase}/api/v1/policies/documents/${resolvedDocId}/file`
            } else if (!fileUrl && resolvedPolicyId) {
                fileUrl = `${apiBase}/api/v1/policies/${resolvedPolicyId}/file`
            } else if (!fileUrl && token && (citation.sourceFile || citation.documentTitle)) {
                try {
                    const policies = await getPoliciesApi()
                    const targetLow = (citation.sourceFile || citation.documentTitle || '').toLowerCase()
                    const matched = policies.find((p: any) => {
                        const pSrc = String(p.source_file || '').toLowerCase()
                        const pTitle = String(p.title || '').toLowerCase()
                        return (
                            (pSrc && (pSrc === targetLow || pSrc.includes(targetLow) || targetLow.includes(pSrc))) ||
                            (pTitle && (pTitle === targetLow || pTitle.includes(targetLow) || targetLow.includes(pTitle)))
                        )
                    })
                    if (matched?.id) {
                        resolvedPolicyId = String(matched.id)
                        fileUrl = `${apiBase}/api/v1/policies/${resolvedPolicyId}/file`
                    }
                } catch {
                    // Continue cleanly to fallback excerpt
                }
            }

            if (fileUrl) {
                try {
                    const res = await fetch(fileUrl, { headers })
                    if (res.status === 403) {
                        if (!active) return
                        setCitationPdfError('Access restricted: Only Supervisor and Admin can open cited PDFs.')
                        setCitationPdfLoading(false)
                        return
                    }
                    if (res.ok) {
                        const blob = await res.blob()
                        if (!active) return
                        const pdfBlob = blob.type === 'application/pdf'
                            ? blob
                            : new Blob([blob], { type: 'application/pdf' })
                        createdUrl = URL.createObjectURL(pdfBlob)
                        setCitationPdfUrl(createdUrl)
                        setCitationPdfLoading(false)
                        return
                    }
                } catch {
                    // Fall back to extracted text below
                }
            }

            const textUrl = resolvedDocId
                ? `${apiBase}/api/v1/policies/documents/${resolvedDocId}/content`
                : resolvedPolicyId
                ? `${apiBase}/api/v1/policies/${resolvedPolicyId}/document`
                : ''

            if (textUrl && token) {
                try {
                    const docRes = await fetch(textUrl, { headers })
                    if (docRes.ok) {
                        const docJson = await docRes.json()
                        if (active && docJson?.full_text) {
                            setCitationFallbackText(docJson.full_text)
                            setCitationPdfError('Original PDF binary is not stored on disk; showing extracted document text instead.')
                            setCitationPdfLoading(false)
                            return
                        }
                    }
                } catch {
                    // Ignore and show excerpt fallback
                }
            }

            if (active) {
                setCitationPdfError('PDF preview is unavailable for this citation; showing retrieved excerpt.')
                setCitationPdfLoading(false)
            }
        }

        void loadCitationPdf(selectedCitation)

        return () => {
            active = false
            if (createdUrl) URL.revokeObjectURL(createdUrl)
        }
    }, [selectedCitation])

    useEffect(() => {
        const urls = objectUrls.current

        return () => {
            urls.forEach(url => URL.revokeObjectURL(url))
            urls.clear()
        }
    }, [])

    function persistSessionsCache(list: ChatSessionSummary[]) {
        if (isTestRuntime) return
        try {
            sessionStorage.setItem('sitesense_chat_sessions_cache', JSON.stringify(list))
        } catch {}
    }

    function persistActiveSessionId(sessionId: string | null) {
        if (isTestRuntime) return
        try {
            if (sessionId) {
                sessionStorage.setItem('sitesense_active_chat_session', sessionId)
            } else {
                sessionStorage.removeItem('sitesense_active_chat_session')
            }
        } catch {}
    }

    async function refreshChatSessions() {
        if (isRefreshingHistoryRef.current) return
        isRefreshingHistoryRef.current = true
        setIsLoadingHistory(true)
        const controller = new AbortController()
        const timeoutId = setTimeout(() => controller.abort(), 8000)

        try {
            const token = getStoredAccessToken()
            if (!token) {
                if (!isTestRuntime) setHistoryOffline(true)
                return
            }

            try {
                const res = await listChatSessionsApi(25, 0, controller.signal)
                const nonEmpty = (res.items || []).filter(
                    s =>
                        !deletedSessionIdsRef.current.has(s.id) &&
                        (s.message_count === undefined || s.message_count > 0 || s.id === backendSessionId.current),
                )
                setChatSessions(nonEmpty)
                setHistoryOffline(false)
                persistSessionsCache(nonEmpty)

                if (!isTestRuntime && !hasRestoredActiveSessionRef.current && !backendSessionId.current) {
                    hasRestoredActiveSessionRef.current = true
                    try {
                        const savedId = sessionStorage.getItem('sitesense_active_chat_session')
                        const match = savedId ? nonEmpty.find(s => s.id === savedId) : undefined
                        if (match) {
                            void selectChatSession(match)
                        }
                    } catch {}
                }
            } catch (err: any) {
                setHistoryOffline(true)
            }
        } finally {
            clearTimeout(timeoutId)
            isRefreshingHistoryRef.current = false
            setIsLoadingHistory(false)
        }
    }

    useEffect(() => {
        void refreshChatSessions()
        const onAuthChanged = () => {
            if (!isRefreshingHistoryRef.current && !isDeletingSessionRef.current) {
                void refreshChatSessions()
            }
        }
        const onPrefetched = () => {
            if (isTestRuntime) return
            try {
                const cached = sessionStorage.getItem('sitesense_chat_sessions_cache')
                if (cached) {
                    const parsed = JSON.parse(cached)
                    if (Array.isArray(parsed) && parsed.length > 0) {
                        setChatSessions(parsed)
                        setHistoryOffline(false)
                    }
                }
            } catch {}
        }
        window.addEventListener('sitesense-auth-changed', onAuthChanged)
        window.addEventListener('sitesense-chat-sessions-prefetched', onPrefetched)
        return () => {
            window.removeEventListener('sitesense-auth-changed', onAuthChanged)
            window.removeEventListener('sitesense-chat-sessions-prefetched', onPrefetched)
        }
    }, [currentUser?.id])

    function mapBackendMessage(dto: ChatMessageDto): ChatMessage {
        const mappedCitations = mapRawCitations(dto.citations || [])
        const isAssistant = dto.role === 'assistant'
        const rawMeta = Array.isArray(dto.attachment_metadata) ? dto.attachment_metadata : []

        const userAttachments: ChatAttachment[] = !isAssistant
            ? rawMeta.map((att, idx) => ({
                id: String(att.id || `${dto.id}-att-${idx}`),
                name: String(att.name || 'Attachment'),
                previewUrl: resolveChatAttachmentUrl(String(att.preview_url || '')),
                type: (att.type as AttachmentType) || 'doc',
                size: typeof att.size === 'number' ? att.size : undefined,
                storagePath: att.storage_path ? String(att.storage_path) : undefined,
            }))
            : []

        return {
            id: dto.id,
            role: isAssistant ? 'assistant' : 'user',
            content: dto.content || '',
            createdAt: dto.created_at || new Date().toISOString(),
            attachments: userAttachments.length > 0 ? userAttachments : undefined,
            citations: mappedCitations.length > 0 ? mappedCitations : undefined,
            violationSnapshots: isAssistant ? mapViolationSnapshots(rawMeta) : undefined,
            ticketMeta: isAssistant ? extractTicketMeta(rawMeta) : undefined,
            auditRunId: dto.audit_run_id ?? undefined,
            route: dto.route ?? undefined,
            totalTokens: dto.total_tokens ?? undefined,
            estimatedCostUsd: dto.estimated_cost_usd ?? undefined,
            latencyMs: dto.latency_ms ?? undefined,
            toolsCalled: Array.isArray(dto.tools_called) ? dto.tools_called : undefined,
            traceId: dto.trace_id ?? undefined,
            traceSpans: Array.isArray(dto.trace_spans) ? dto.trace_spans : undefined,
        }
    }

    async function selectChatSession(session: ChatSessionSummary) {
        if (isStreaming || isLoadingSessionMessages) return
        if (activeSessionId === session.id) return

        setIsLoadingSessionMessages(true)
        setSelectedCitation(null)
        setCitedDocumentsPanel([])
        setAttachmentError('')

        try {
            const res = await getChatMessagesApi(session.id, 100, 0)
            backendSessionId.current = session.id
            setActiveSessionId(session.id)
            persistActiveSessionId(session.id)

            const loadedMessages = (res.items || []).map(mapBackendMessage)
            // Persist each message's attachment metadata into sessionStorage
            // so that when the user leaves and returns, attachments are restored
            // without needing a DB change.
            const attachmentCache: Record<string, ChatAttachment[]> = {}
            loadedMessages.forEach(msg => {
                if (msg.attachments && msg.attachments.length > 0) {
                    attachmentCache[msg.id] = msg.attachments
                }
            })
            if (loadedMessages.length > 0) {
                sessionStorage.setItem(
                    `sessionsense-chat-attachments-${session.id}`,
                    JSON.stringify(attachmentCache),
                )
            }

            if (loadedMessages.length === 0) {
                setMessages([
                    {
                        id: createId(),
                        role: 'assistant',
                        content: `Resumed conversation "${session.title}". Ask a follow-up question or attach new media.`,
                        createdAt: new Date().toISOString(),
                    },
                ])
            } else {
                // Restore any previously cached attachments for this session
                const cached = JSON.parse(
                    sessionStorage.getItem(`sessionsense-chat-attachments-${session.id}`) || '{}',
                )
                const restoredMessages = loadedMessages.map(msg => {
                    const cachedAtts = cached[msg.id] || msg.attachments
                    return { ...msg, attachments: cachedAtts || undefined }
                })
                setMessages(restoredMessages)
            }

        } catch (err) {
            console.warn('Failed to load chat session messages:', err)
        } finally {
            setIsLoadingSessionMessages(false)
        }
    }

    async function handleDeleteSession(
        event: React.MouseEvent<HTMLButtonElement>,
        sessionId: string,
    ) {
        event.stopPropagation()
        if (isStreaming || deletingSessionId === sessionId) return
        isDeletingSessionRef.current = true
        setDeletingSessionId(sessionId)
        setAttachmentError('')

        try {
            if (!getStoredAccessToken() && !isTestRuntime) {
                setAttachmentError('Authentication required. Please sign in again to delete this conversation.')
                return
            }

            try {
                await deleteChatSessionApi(sessionId)
            } catch (err: any) {
                if (err?.status !== 404) {
                    throw err
                }
            }

            deletedSessionIdsRef.current.add(sessionId)
            setChatSessions(prev => {
                const next = prev.filter(s => s.id !== sessionId)
                persistSessionsCache(next)
                return next
            })
            if (activeSessionId === sessionId) {
                startNewChat()
            }
        } catch (err: any) {
            console.warn('Failed to delete chat session:', err)
            setAttachmentError(err?.message || 'Failed to delete conversation from server.')
        } finally {
            isDeletingSessionRef.current = false
            setDeletingSessionId(null)
        }
    }

    function addFiles(fileList: FileList | null) {
        if (!fileList) return

        setAttachmentError('')

        const files = Array.from(fileList)

        const validFiles = files.filter(file => {
            const ext = file.name.slice(file.name.lastIndexOf('.')).toLowerCase()
            const isAllowed =
                file.type.startsWith('image/') ||
                file.type.startsWith('video/') ||
                file.type === 'application/pdf' ||
                file.type.includes('spreadsheet') ||
                file.type.includes('excel') ||
                file.type === 'text/csv' ||
                file.type === 'text/tab-separated-values' ||
                file.type === 'text/plain' ||
                file.type === 'text/markdown' ||
                file.type === 'application/json' ||
                file.type === 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' ||
                file.type === 'application/msword' ||
                /\.(jpe?g|png|webp|bmp|tiff|mp4|mov|avi|webm|mkv|pdf|docx?|xlsx?|xlsm|csv|tsv|txt|md|json|log|rtf)$/i.test(ext)

            if (!isAllowed) {
                setAttachmentError(
                    'Unsupported file format. Please upload photos, videos, PDFs, Word (.docx), text (.txt/.md/.json), or Excel (.xlsx, .xls, .csv).'
                )
                return false
            }

            if (file.size > 50 * 1024 * 1024) {
                setAttachmentError('Each file must be 50 MB or smaller.')
                return false
            }

            return true
        })

        const remainingSlots = 4 - attachments.length
        const selectedFiles = validFiles.slice(0, remainingSlots)

        if (validFiles.length > remainingSlots) {
            setAttachmentError('You can attach up to 4 files per message.')
        }

        const newAttachments = selectedFiles.map(file => {
            const previewUrl = URL.createObjectURL(file)
            objectUrls.current.add(previewUrl)
            const type = detectFileType(file)

            return {
                id: createId(),
                name: file.name,
                previewUrl,
                type,
                file,
                size: file.size,
            }
        })

        setAttachments(previous => [...previous, ...newAttachments])
    }

    function removeAttachment(id: string) {
        setAttachments(previous => {
            const removed = previous.find(item => item.id === id)

            if (removed) {
                URL.revokeObjectURL(removed.previewUrl)
                objectUrls.current.delete(removed.previewUrl)
            }

            return previous.filter(item => item.id !== id)
        })
    }

    async function handleCopyMessage(messageId: string, text: string) {
        if (!text) return
        try {
            if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
                await navigator.clipboard.writeText(text)
            }
        } catch {
            // Clipboard may be unavailable in restricted contexts.
        }
        setCopiedMessageId(messageId)
        window.setTimeout(() => {
            setCopiedMessageId(prev => (prev === messageId ? null : prev))
        }, 1800)
    }

    async function sendMessage(
        overrideQuestion?: string,
        options?: { truncateAtIndex?: number },
    ) {
        const question = (overrideQuestion ?? input).trim()

        if ((!question && attachments.length === 0) || isStreaming) {
            return
        }

        const sentAttachments = [...attachments]

        const userMessage: ChatMessage = {
            id: createId(),
            role: 'user',
            content: question,
            createdAt: new Date().toISOString(),
            attachments: sentAttachments,
        }

        const assistantId = createId()

        const assistantMessage: ChatMessage = {
            id: assistantId,
            role: 'assistant',
            content: '',
            createdAt: new Date().toISOString(),
            liveToolSteps: [],
            isStreamingMessage: true,
        }

        setMessages(previous => {
            const base =
                typeof options?.truncateAtIndex === 'number'
                    ? previous.slice(0, options.truncateAtIndex)
                    : previous
            return [...base, userMessage, assistantMessage]
        })

        setEditingMessageId(null)
        setEditingDraft('')

        setInput('')
        setAttachments([])
        setAttachmentError('')
        setSelectedCitation(null)
        setIsStreaming(true)

        try {
            let handledByLiveBackend = false
            const token = getStoredAccessToken()

            if (token) {
                try {
                    if (!backendSessionId.current) {
                        const siteUuid =
                            currentUser?.siteId &&
                            /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
                                currentUser.siteId,
                            )
                                ? currentUser.siteId
                                : undefined
                        try {
                            const session = await createChatSessionApi('New Conversation', siteUuid)
                            backendSessionId.current = session.id
                            setActiveSessionId(session.id)
                            persistActiveSessionId(session.id)
                        } catch (initErr: any) {
                            throw initErr
                        }
                    }

                    const uploadedAttachmentMetadata: Array<{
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
                                    backendSessionId.current || undefined
                                )
                                uploadedAttachmentMetadata.push({
                                    id: uploaded.id,
                                    name: uploaded.name,
                                    type: uploaded.type,
                                    size: uploaded.size,
                                    preview_url: uploaded.download_url,
                                    storage_path: uploaded.path,
                                })
                            } catch {
                                uploadedAttachmentMetadata.push({
                                    name: att.name,
                                    type: att.type || 'doc',
                                    size: att.size,
                                })
                            }
                        } else {
                            uploadedAttachmentMetadata.push({
                                name: att.name,
                                type: att.type || 'doc',
                                size: att.size,
                            })
                        }
                    }

                    const primaryMediaId = uploadedAttachmentMetadata.find(a => a.id)?.id

                    let result: Awaited<ReturnType<typeof sendChatMessageApi>>
                    try {
                        result = await sendChatMessageStreamApi(
                            backendSessionId.current,
                            question || 'Review attached media files',
                            primaryMediaId,
                            uploadedAttachmentMetadata,
                            {
                                onEvent: evt => {
                                    if (evt.type === 'route') {
                                        setMessages(previous =>
                                            previous.map(message =>
                                                message.id === assistantId
                                                    ? { ...message, route: evt.route }
                                                    : message,
                                            ),
                                        )
                                    } else if (evt.type === 'tool') {
                                        const stepNo = evt.step || 1
                                        setMessages(previous =>
                                            previous.map(message => {
                                                if (message.id !== assistantId) return message
                                                const prevSteps = message.liveToolSteps || []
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
                                                        ? prevSteps.map((s, i) =>
                                                              i === idx ? updatedStep : s,
                                                          )
                                                        : [...prevSteps, updatedStep]
                                                return { ...message, liveToolSteps: nextSteps }
                                            }),
                                        )
                                    } else if (evt.type === 'token') {
                                        setMessages(previous =>
                                            previous.map(message =>
                                                message.id === assistantId
                                                    ? {
                                                          ...message,
                                                          content: `${message.content || ''}${evt.text}`,
                                                      }
                                                    : message,
                                            ),
                                        )
                                    } else if (evt.type === 'citations' && Array.isArray(evt.citations)) {
                                        const liveMapped = mapRawCitations(evt.citations)
                                        setMessages(previous =>
                                            previous.map(message =>
                                                message.id === assistantId
                                                    ? { ...message, citations: liveMapped }
                                                    : message,
                                            ),
                                        )
                                    }
                                },
                            },
                        )
                    } catch (streamErr: any) {
                        if (
                            streamErr instanceof ApiException &&
                            (streamErr.status === 404 || streamErr.status === 405)
                        ) {
                            result = await sendChatMessageApi(
                                backendSessionId.current,
                                question || 'Review attached media files',
                                primaryMediaId,
                                uploadedAttachmentMetadata,
                            )
                        } else {
                            throw streamErr
                        }
                    }

                    if (result?.assistant_message) {
                        const rawCitations = result.citations || result.assistant_message.citations || []
                        const mappedCitations = mapRawCitations(rawCitations)

                        const violationSnapshots = mapViolationSnapshots(
                            result.assistant_message.attachment_metadata,
                        )
                        const ticketMeta = extractTicketMeta(
                            result.assistant_message.attachment_metadata,
                        )

                        setMessages(previous =>
                            previous.map(message =>
                                message.id === assistantId
                                    ? {
                                        ...message,
                                        content: result.assistant_message.content,
                                        citations: mappedCitations,
                                        violationSnapshots,
                                        ticketMeta,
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
                                    : message,
                            ),
                        )
                        handledByLiveBackend = true
                        void refreshChatSessions()
                    }
                } catch (apiErr) {
                    console.warn('Live chat API call fallback:', apiErr)
                    const fallbackDetail = apiErr instanceof ApiException && apiErr.status >= 500
                        ? 'The backend could not complete this message. Please try again shortly.'
                        : apiErr instanceof ApiException && apiErr.status > 0
                            ? `The request could not be completed (${apiErr.status}): ${apiErr.message}`
                            : 'Unable to reach the live SiteSense Intelligence backend. Please ensure the backend server and PostgreSQL database are running.'
                    setMessages(previous =>
                        previous.map(message =>
                            message.id === assistantId
                                ? {
                                    ...message,
                                    content: fallbackDetail,
                                }
                                : message,
                        ),
                    )
                    handledByLiveBackend = true
                }
            }

            if (!handledByLiveBackend) {
                setMessages(previous =>
                    previous.map(message =>
                        message.id === assistantId
                            ? {
                                ...message,
                                content: token
                                    ? 'Unable to reach the live SiteSense Intelligence backend. Please ensure the backend server and PostgreSQL database are running.'
                                    : 'Authentication required. Please sign in again to use SiteSense Intelligence.',
                            }
                            : message,
                    ),
                )
            }
        } catch {
            setMessages(previous =>
                previous.map(message =>
                    message.id === assistantId
                        ? {
                            ...message,
                            content:
                                'The request could not be processed. Please check your backend connection and try again.',
                        }
                        : message,
                ),
            )
        } finally {
            setIsStreaming(false)
        }
    }

    function startNewChat() {
        if (isStreaming) return

        backendSessionId.current = null
        setActiveSessionId(null)
        persistActiveSessionId(null)

        setMessages([
            {
                id: createId(),
                role: 'assistant',
                content:
                    'New conversation started. What would you like help with?',
                createdAt: new Date().toISOString(),
            },
        ])

        setSelectedCitation(null)
        setCitedDocumentsPanel([])
        setInput('')
        setAttachments([])
        setAttachmentError('')
        setEditingMessageId(null)
        setEditingDraft('')
    }

    const firstName = (currentUser?.name || 'there').split(' ')[0]
    const showGeminiHero = messages.length <= 1 && activeSessionId === null
    const hasRightDrawer = Boolean(selectedCitation && canOpenCitedPdf)
    const activeSessionRecord = activeSessionId
        ? chatSessions.find(s => s.id === activeSessionId)
        : undefined
    const firstUserMessageText =
        messages.find(m => m.role === 'user' && m.content.trim())?.content.trim() || ''
    const activeChatTitle = activeSessionRecord?.title?.trim()
        ? activeSessionRecord.title.trim()
        : firstUserMessageText
          ? firstUserMessageText.length > 52
              ? `${firstUserMessageText.slice(0, 52)}…`
              : firstUserMessageText
          : 'New conversation'
    const { mode: uiStateMode, resetMode } = useUiState()

    if (uiStateMode !== 'normal') {
        return (
            <div className="space-y-4">
                <ScreenState
                    kind={uiStateMode}
                    title={
                        uiStateMode === 'loading'
                            ? 'ReAct AI agent reasoning in progress...'
                            : uiStateMode === 'empty'
                              ? 'No conversation history yet'
                              : uiStateMode === 'no_results'
                                ? 'No matching policy or inspection records found'
                                : uiStateMode === 'service_unavailable'
                                  ? 'AI Intelligence service unavailable'
                                  : 'Chat agent permission denied'
                    }
                    description={
                        uiStateMode === 'loading'
                            ? 'Retrieving grounded compliance clauses, visual detections, and tool outputs.'
                            : uiStateMode === 'empty'
                              ? 'Start a new conversation or attach an image, video, or PDF to begin.'
                              : uiStateMode === 'no_results'
                                ? 'No sessions or evidence records matched your query.'
                                : uiStateMode === 'service_unavailable'
                                  ? 'Unable to reach the live SiteSense intelligence backend. Please retry.'
                                  : 'Your role does not have permission to invoke this agent capability.'
                    }
                    actionLabel={
                        uiStateMode === 'service_unavailable'
                            ? 'Retry connection'
                            : 'Return to live chat'
                    }
                    onAction={() => {
                        resetMode()
                        if (uiStateMode === 'service_unavailable') {
                            void refreshChatSessions()
                        }
                    }}
                />
            </div>
        )
    }

    return (
        <div className="flex min-h-0 flex-1 flex-col">
            <div
                className={`grid min-h-0 flex-1 grid-cols-1 bg-white ${
                    hasRightDrawer
                        ? 'xl:grid-cols-[270px_minmax(0,1fr)_440px] 2xl:grid-cols-[270px_minmax(0,1fr)_500px]'
                        : 'xl:grid-cols-[270px_minmax(0,1fr)]'
                }`}
            >
                {/* Mobile backdrop for the second (history) sidebar */}
                {mobileHistoryOpen && (
                    <div
                        aria-hidden="true"
                        onClick={() => setMobileHistoryOpen(false)}
                        className="fixed inset-0 z-30 bg-black/40 xl:hidden"
                    />
                )}

                {/* Gemini-style Left Navigation & Chat History Rail — flush left beside app sidebar */}
                <aside
                    className={`flex min-h-0 flex-col border-r border-slate-200/70 bg-[#F0F4F9] p-3.5 text-slate-800 max-xl:fixed max-xl:inset-y-0 max-xl:left-0 max-xl:z-40 max-xl:w-[280px] max-xl:shadow-2xl max-xl:transition-transform max-xl:duration-300 ${
                        mobileHistoryOpen ? 'max-xl:translate-x-0' : 'max-xl:-translate-x-full'
                    }`}
                >
                    <div className="mb-2 flex items-center justify-end xl:hidden">
                        <button
                            type="button"
                            aria-label="Close chat history"
                            onClick={() => setMobileHistoryOpen(false)}
                            className="rounded-full p-1.5 text-slate-500 transition hover:bg-white/80 hover:text-slate-800"
                        >
                            <X size={16} />
                        </button>
                    </div>
                    <div className="relative" ref={traceDropdownRef}>
                        <div className="flex items-center justify-between gap-2">
                            <button
                                type="button"
                                onClick={() => {
                                    setMobileHistoryOpen(false)
                                    startNewChat()
                                }}
                                disabled={isStreaming}
                                className="inline-flex w-fit items-center gap-2.5 rounded-full bg-[#D3E3FD] px-4 py-2.5 text-sm font-medium text-[#041E49] shadow-2xs transition hover:bg-[#C2D8FC] disabled:opacity-50"
                            >
                                <Plus size={17} />
                                New conversation
                            </button>

                            <button
                                type="button"
                                aria-label="Agent trace"
                                title="Agent trace"
                                aria-expanded={traceDropdownOpen}
                                onClick={() => setTraceDropdownOpen((v) => !v)}
                                className={`inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full border transition ${
                                    traceDropdownOpen
                                        ? 'border-blue-200 bg-blue-50 text-blue-700'
                                        : 'border-slate-200 bg-white/80 text-slate-500 hover:bg-white hover:text-slate-800'
                                }`}
                            >
                                <Activity size={16} />
                            </button>
                        </div>

                        {traceDropdownOpen ? (
                            <div className="absolute left-0 top-full z-20 mt-2 w-[min(22rem,calc(100vw-2rem))]">
                                {(() => {
                                    const lastAssistant = [...messages].reverse().find((m) => m.role === 'assistant' && !m.isStreamingMessage)
                                    if (!lastAssistant) {
                                        return (
                                            <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-[11px] text-slate-500 shadow-lg">
                                                Agent trace will appear after an assistant reply.
                                            </div>
                                        )
                                    }
                                    const hasTrace = Boolean(lastAssistant.route || lastAssistant.toolsCalled?.length || lastAssistant.latencyMs != null || lastAssistant.estimatedCostUsd != null || lastAssistant.traceId || lastAssistant.traceSpans?.length)
                                    if (!hasTrace) {
                                        return (
                                            <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-[11px] text-slate-500 shadow-lg">
                                                No trace data available for the latest answer.
                                            </div>
                                        )
                                    }
                                    return (
                                        <div className="max-h-[60vh] overflow-auto rounded-lg shadow-lg">
                                            <AgentTraceViewer message={lastAssistant} defaultOpen hideToggle className="mt-0" />
                                        </div>
                                    )
                                })()}
                            </div>
                        ) : null}
                    </div>

                    <div className="mt-5 flex min-h-0 flex-1 flex-col">
                        <div className="mb-2 flex items-center justify-between px-2">
                            <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                                <History size={12} />
                                Chat History
                            </span>
                            <button
                                type="button"
                                aria-label="Refresh chat history"
                                title="Refresh chat history"
                                onClick={() => void refreshChatSessions()}
                                disabled={isLoadingHistory}
                                className="rounded-full p-1.5 text-slate-500 transition hover:bg-white/80 hover:text-blue-700 disabled:opacity-50"
                            >
                                <RefreshCw size={13} className={isLoadingHistory ? 'animate-spin' : ''} />
                            </button>
                        </div>

                        {activeSessionId === null && (
                            <div className="mb-1.5 flex items-center justify-between rounded-full bg-[#D3E3FD]/70 px-3.5 py-2 text-xs font-medium text-[#041E49]">
                                <span className="flex items-center gap-2 truncate">
                                    <MessageSquare size={14} className="shrink-0 text-blue-700" />
                                    <span className="truncate">Current conversation</span>
                                </span>
                                <span className="ml-2 shrink-0 rounded-full bg-white/80 px-2 py-0.5 text-[10px] font-semibold text-blue-700">
                                    Active
                                </span>
                            </div>
                        )}

                        <div className="min-h-0 flex-1 space-y-1 overflow-y-auto pr-0.5">
                            {isLoadingHistory && chatSessions.length === 0 ? (
                                <div className="space-y-2 px-1 py-2">
                                    <div className="h-9 animate-pulse rounded-full bg-white/70" />
                                    <div className="h-9 animate-pulse rounded-full bg-white/70" />
                                    <div className="h-9 animate-pulse rounded-full bg-white/70" />
                                </div>
                            ) : chatSessions.length === 0 ? (
                                <div className="rounded-2xl bg-white/60 px-3.5 py-4 text-center text-xs leading-5 text-slate-500">
                                    <p>No saved conversations yet. Send a message to save history.</p>
                                    {historyOffline && (
                                        <p className="mt-1.5 text-[11px] font-medium text-amber-700">
                                            Backend unreachable — start the server and click refresh.
                                        </p>
                                    )}
                                </div>
                            ) : (
                                chatSessions.map(session => {
                                    const isActive = activeSessionId === session.id
                                    const displayTitle = session.title || 'SiteSense Conversation'
                                    const timeLabel = formatRelativeSessionTime(
                                        session.updated_at || session.created_at,
                                    )

                                    return (
                                        <div
                                            key={session.id}
                                            className={`group flex items-center gap-1 rounded-full px-3 py-2 transition ${
                                                isActive
                                                    ? 'bg-[#D3E3FD] text-[#041E49]'
                                                    : 'text-slate-700 hover:bg-[#E3E9F1]'
                                            }`}
                                        >
                                            <button
                                                type="button"
                                                onClick={() => {
                                                    setMobileHistoryOpen(false)
                                                    void selectChatSession(session)
                                                }}
                                                disabled={isStreaming || isLoadingSessionMessages}
                                                className="flex min-w-0 flex-1 items-center gap-2.5 text-left disabled:opacity-60"
                                                title={displayTitle}
                                            >
                                                <MessageSquare
                                                    size={14}
                                                    className={`shrink-0 ${
                                                        isActive ? 'text-blue-700' : 'text-slate-500'
                                                    }`}
                                                />
                                                <div className="min-w-0 flex-1">
                                                    <p className="truncate text-xs font-medium leading-snug">
                                                        {displayTitle}
                                                    </p>
                                                    {timeLabel && (
                                                        <p className="truncate text-[10px] text-slate-500">
                                                            {timeLabel}
                                                        </p>
                                                    )}
                                                </div>
                                            </button>

                                            <button
                                                type="button"
                                                aria-label={`Delete ${displayTitle}`}
                                                title="Delete conversation"
                                                onClick={e => void handleDeleteSession(e, session.id)}
                                                disabled={isStreaming || deletingSessionId === session.id}
                                                className="shrink-0 rounded-full p-1 text-slate-500 opacity-65 transition hover:bg-red-100 hover:text-red-600 group-hover:opacity-100 focus:opacity-100 disabled:opacity-40"
                                            >
                                                <Trash2 size={13} />
                                            </button>
                                        </div>
                                    )
                                })
                            )}
                        </div>
                    </div>
                </aside>

                {/* Gemini-style Center Conversation Canvas */}
                <section className="flex min-h-0 min-w-0 flex-col overflow-hidden bg-white">
                    <div className="grid shrink-0 grid-cols-[1fr_auto_1fr] items-center border-b border-slate-100 px-4 py-3 sm:px-6">
                        <div className="flex items-center justify-self-start">
                            <button
                                type="button"
                                aria-label="Open chat history"
                                aria-expanded={mobileHistoryOpen}
                                onClick={() => setMobileHistoryOpen(open => !open)}
                                className="rounded-full p-1.5 text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 xl:hidden"
                            >
                                <PanelLeftOpen size={17} />
                            </button>
                        </div>

                        <h2
                            title={activeChatTitle}
                            className="max-w-[56vw] justify-self-center truncate text-center text-sm font-semibold tracking-tight text-slate-800 sm:text-base"
                        >
                            {activeChatTitle}
                        </h2>

                        <div className="shrink-0 justify-self-end" />
                    </div>

                    <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6">
                        <div className="flex w-full flex-col space-y-6">
                            {isLoadingSessionMessages && (
                                <div className="flex items-center gap-2 rounded-2xl bg-[#F0F4F9] px-4 py-2.5 text-xs font-medium text-slate-700">
                                    <LoaderCircle size={15} className="animate-spin text-blue-600" />
                                    Loading conversation history...
                                </div>
                            )}

                            {showGeminiHero && (
                                <div className="py-4 sm:py-8">
                                    <h1 className="bg-gradient-to-r from-[#1A73E8] via-[#6C47FF] to-[#0D9488] bg-clip-text text-3xl font-semibold tracking-tight text-transparent sm:text-4xl">
                                        Hello, {firstName}
                                    </h1>
                                    <p className="mt-2 text-lg font-normal text-slate-500 sm:text-xl">
                                        How can I help with safety & compliance today?
                                    </p>
                                </div>
                            )}

                            {messages.map((message, idx) => {
                                if (showGeminiHero && idx === 0 && message.role === 'assistant') {
                                    return (
                                        <p key={message.id} className="text-xs text-slate-400">
                                            {message.content}
                                        </p>
                                    )
                                }

                                const isUser = message.role === 'user'
                                const isCopied = copiedMessageId === message.id
                                const isEditingThis = editingMessageId === message.id
                                const prevUserIndex = !isUser
                                    ? (() => {
                                          for (let j = idx - 1; j >= 0; j -= 1) {
                                              if (messages[j]?.role === 'user') return j
                                          }
                                          return -1
                                      })()
                                    : -1
                                const isWelcomeAssistant = !isUser && idx === 0 && prevUserIndex < 0
                                const hasNextUserTurn =
                                    !isUser && messages[idx + 1]?.role === 'user'

                                const messageBody = (
                                    <>
                                    {message.role === 'assistant' &&
                                        message.liveToolSteps &&
                                        message.liveToolSteps.length > 0 && (
                                            <div
                                                aria-label="Live agent tool steps"
                                                className="mb-2.5 flex flex-wrap gap-1.5"
                                            >
                                                {message.liveToolSteps.map(step => (
                                                    <span
                                                        key={`${step.step}-${step.tool}`}
                                                        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                                                            step.phase === 'complete'
                                                                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                                                                : 'border-blue-200 bg-blue-50 text-blue-700'
                                                        }`}
                                                    >
                                                        {step.phase === 'complete' ? (
                                                            <CheckCircle2 size={11} />
                                                        ) : (
                                                            <LoaderCircle
                                                                size={11}
                                                                className="animate-spin"
                                                            />
                                                        )}
                                                        {step.label}
                                                    </span>
                                                ))}
                                            </div>
                                        )}
                                    {message.content && (
                                        message.role === 'assistant' ? (
                                            <FormattedMessage content={message.content} />
                                        ) : isEditingThis ? (
                                            <div className="rounded-2xl border border-blue-300 bg-[#F0F4F9] p-3 shadow-xs">
                                                <textarea
                                                    aria-label="Edit user prompt"
                                                    value={editingDraft}
                                                    onChange={e => setEditingDraft(e.target.value)}
                                                    rows={3}
                                                    className="w-full resize-none rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-500 focus:outline-none"
                                                />
                                                <div className="mt-2 flex items-center justify-end gap-2">
                                                    <button
                                                        type="button"
                                                        onClick={() => {
                                                            setEditingMessageId(null)
                                                            setEditingDraft('')
                                                        }}
                                                        className="rounded-full px-3 py-1 text-xs font-medium text-slate-600 transition hover:bg-slate-200/70"
                                                    >
                                                        Cancel
                                                    </button>
                                                    <button
                                                        type="button"
                                                        disabled={!editingDraft.trim() || isStreaming}
                                                        onClick={() => {
                                                            const nextPrompt = editingDraft.trim()
                                                            if (!nextPrompt) return
                                                            void sendMessage(nextPrompt, {
                                                                truncateAtIndex: idx,
                                                            })
                                                        }}
                                                        className="rounded-full bg-[#1A73E8] px-3.5 py-1 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-40"
                                                    >
                                                        Send
                                                    </button>
                                                </div>
                                            </div>
                                        ) : (
                                            <p className="whitespace-pre-wrap text-left text-sm leading-relaxed">
                                                {message.content}
                                            </p>
                                        )
                                    )}

                                    {message.attachments &&
                                        message.attachments.length > 0 && (
                                            <div className="mt-2.5 flex flex-wrap justify-start gap-2.5">
                                                {message.attachments.map(
                                                    attachment => (
                                                        <div
                                                            key={attachment.id}
                                                            className="w-40 shrink-0 overflow-hidden rounded-xl border border-slate-300/60 bg-black/15 sm:w-44"
                                                        >
                                                            {attachment.type === 'video' || attachment.type === 'image' || !attachment.type ? (
                                                                <HistoryAttachmentMedia
                                                                    attachment={attachment}
                                                                    onEnlarge={resolvedUrl => {
                                                                        const allAtts = message.attachments || []
                                                                        const gallery = buildChatLightboxGallery(
                                                                            allAtts,
                                                                            attachment.id,
                                                                            resolvedUrl,
                                                                        )
                                                                        const clickedIdx = Math.max(
                                                                            0,
                                                                            allAtts.findIndex(att => att.id === attachment.id),
                                                                        )
                                                                        setLightboxState({
                                                                            images: gallery,
                                                                            index: clickedIdx,
                                                                        })
                                                                    }}
                                                                />
                                                            ) : (
                                                                <button
                                                                    type="button"
                                                                    onClick={() => {
                                                                        const allAtts = message.attachments || []
                                                                        const gallery = buildChatLightboxGallery(allAtts)
                                                                        const clickedIdx = Math.max(
                                                                            0,
                                                                            allAtts.findIndex(att => att.id === attachment.id),
                                                                        )
                                                                        setLightboxState({
                                                                            images: gallery,
                                                                            index: clickedIdx,
                                                                        })
                                                                    }}
                                                                    aria-label={`Enlarge ${attachment.name}`}
                                                                    title={`Click to view ${attachment.name} in 3/4 view`}
                                                                    className={`group relative flex h-28 w-full cursor-zoom-in flex-col items-center justify-center p-2 text-center transition hover:brightness-110 ${
                                                                        attachment.type === 'pdf'
                                                                            ? 'bg-red-950/40'
                                                                            : attachment.type === 'excel'
                                                                                ? 'bg-emerald-950/40'
                                                                                : 'bg-slate-800/70'
                                                                    }`}
                                                                >
                                                                    {attachment.type === 'pdf' ? (
                                                                        <>
                                                                            <FileText size={32} className="text-red-400" />
                                                                            <span className="mt-1 text-[11px] font-bold uppercase text-red-300">
                                                                                PDF Document
                                                                            </span>
                                                                        </>
                                                                    ) : attachment.type === 'excel' ? (
                                                                        <>
                                                                            <FileSpreadsheet size={32} className="text-emerald-400" />
                                                                            <span className="mt-1 text-[11px] font-bold uppercase text-emerald-300">
                                                                                Excel Sheet
                                                                            </span>
                                                                        </>
                                                                    ) : (
                                                                        <>
                                                                            <FileText size={30} className="text-slate-300" />
                                                                            <span className="mt-1 text-[11px] font-bold uppercase text-slate-200">
                                                                                Document
                                                                            </span>
                                                                        </>
                                                                    )}
                                                                    <span className="absolute right-1.5 top-1.5 rounded bg-black/60 p-1 text-white opacity-0 transition group-hover:opacity-100">
                                                                        <Maximize2 size={12} />
                                                                    </span>
                                                                </button>
                                                            )}
                                                            <p className="truncate bg-black/40 px-2 py-1 text-xs text-white" title={attachment.name}>
                                                                {attachment.name}
                                                            </p>
                                                        </div>
                                                    ),
                                                )}
                                            </div>
                                        )}

                                    {message.violationSnapshots &&
                                        message.violationSnapshots.length > 0 && (
                                            <ViolationSnapshotsGallery
                                                snapshots={message.violationSnapshots}
                                            />
                                        )}

                                    {message.citations && message.citations.length > 0 && (
                                        <div className="mt-4 pt-3.5 border-t border-slate-200">
                                            <div className="flex items-center justify-between mb-2">
                                                <div className="flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-slate-500">
                                                    <FileText size={13} className="text-blue-600" />
                                                    Grounded Knowledge Citations ({message.citations.length})
                                                </div>
                                                <span className="text-[10px] font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full">
                                                    Verified Policy
                                                </span>
                                            </div>
                                            <div className="flex flex-wrap gap-2">
                                                {message.citations.map((c) => {
                                                    const info = parseCitationInfo(c.title, c.source, c.excerpt)
                                                    return (
                                                        <button
                                                            key={c.id}
                                                            type="button"
                                                            onClick={() => {
                                                                if (!canOpenCitedPdf) {
                                                                    setCitationAccessNotice(
                                                                        'Only Supervisor and Admin can open cited PDFs.'
                                                                    )
                                                                    return
                                                                }
                                                                setCitationAccessNotice('')
                                                                setCitedDocumentsPanel(message.citations || [c])
                                                                setSelectedCitation(c)
                                                            }}
                                                            className={`group inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs text-slate-800 shadow-xs transition text-left ${
                                                                !canOpenCitedPdf
                                                                    ? 'cursor-not-allowed border-slate-200 bg-slate-100/80 opacity-85'
                                                                    : selectedCitation?.id === c.id && selectedCitation?.source === c.source
                                                                    ? 'cursor-pointer border-blue-500 bg-blue-50 ring-1 ring-blue-300'
                                                                    : 'cursor-pointer border-blue-200 bg-slate-50/70 hover:bg-blue-50 hover:border-blue-300'
                                                            }`}
                                                            title={
                                                                canOpenCitedPdf
                                                                    ? 'Click to open and read PDF in right-side document viewer'
                                                                    : 'Restricted: Only Supervisor and Admin can open cited PDFs'
                                                            }
                                                        >
                                                            <span className="rounded-md bg-blue-600 px-1.5 py-0.5 text-[10px] font-bold text-white tracking-wide">
                                                                {info.code}
                                                            </span>
                                                            <span className="font-semibold text-slate-800 group-hover:text-blue-900">
                                                                {info.cleanTitle}
                                                            </span>
                                                            <span className="text-[11px] font-semibold text-blue-600">
                                                                · {info.pageStr}
                                                            </span>
                                                            {!canOpenCitedPdf && (
                                                                <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                                                                    Supervisor / Admin only
                                                                </span>
                                                            )}
                                                        </button>
                                                    )
                                                })}
                                            </div>
                                            {citationAccessNotice && !canOpenCitedPdf && (
                                                <p className="mt-2 text-[11px] font-medium text-amber-700">
                                                    {citationAccessNotice}
                                                </p>
                                            )}
                                        </div>
                                    )}

                                    {/* Human-in-the-Loop Ticket Approval Gate (Excel Feature 4.8) */}
                                    {message.role === 'assistant' && (() => {
                                        const raiseToolCall = (message.toolsCalled || []).find(
                                            (tc: any) =>
                                                (tc?.tool === 'raise_ticket' || tc?.name === 'raise_ticket') &&
                                                tc?.result?.success &&
                                                tc?.result?.ticket_id,
                                        )
                                        const ticketMeta = message.ticketMeta
                                        const match = message.content?.match(/Proposed (?:Human Review|Remediation) Ticket:\s*`([^`]+)`\s*\(Ticket ID:\s*`([a-f0-9\-]{36})`\)/i)
                                            || message.content?.match(/`?(TCK-[A-Z0-9]+)`?.*?(?:Ticket ID:\s*`?([a-f0-9\-]{36})`?)/i)
                                            || message.content?.match(/`?(TCK-[A-Z0-9]+)`?/i)

                                        if (!ticketMeta && !raiseToolCall && !match) return null

                                        const toolRes = raiseToolCall?.result || {}
                                        const ticketId = String(ticketMeta?.ticketId || toolRes.ticket_id || match?.[2] || match?.[1] || '')
                                        const ticketCode = String(
                                            ticketMeta?.code || toolRes.ticket_code || match?.[1] || (ticketId ? `TCK-${ticketId.slice(0, 8).toUpperCase()}` : 'TCK-PROPOSED'),
                                        )
                                        if (!ticketId) return null
                                        const isHumanReviewTicket =
                                            ticketMeta?.ticketType === 'human_review'
                                            || toolRes.ticket_type === 'human_review'
                                            || /Proposed Human Review Ticket/i.test(message.content || '')
                                        const ticketType: 'human_review' | 'remediation' = isHumanReviewTicket
                                            ? 'human_review'
                                            : 'remediation'
                                        const canActOnThisTicket = isHumanReviewTicket
                                            ? canApproveHumanReviewTickets
                                            : canApproveTickets
                                        const ticketPriority = String(ticketMeta?.priority || toolRes.priority || 'high').toUpperCase()
                                        const currentTicket = ticketState[ticketId]
                                        const persistedStatus =
                                            ticketMeta?.status === 'approved' || ticketMeta?.status === 'resolved'
                                                ? 'approved'
                                                : ticketMeta?.status === 'rejected'
                                                ? 'rejected'
                                                : toolRes.status === 'approved' || toolRes.status === 'resolved'
                                                ? 'approved'
                                                : toolRes.status === 'rejected'
                                                ? 'rejected'
                                                : undefined
                                        const effectiveStatus = currentTicket?.status && currentTicket.status !== 'proposed'
                                            ? currentTicket.status
                                            : (persistedStatus || currentTicket?.status || 'proposed')
                                        const isDecided = effectiveStatus === 'approved' || effectiveStatus === 'rejected'
                                        const approverLabel = currentTicket?.approver || ticketMeta?.approverName || toolRes.approver_name
                                        const approvedTimeLabel =
                                            currentTicket?.time
                                            || (ticketMeta?.approvedAt ? formatStandardDateTime(ticketMeta.approvedAt) : undefined)
                                            || (toolRes.approved_at ? formatStandardDateTime(toolRes.approved_at) : undefined)
                                        const dispatchedToLabel =
                                            currentTicket?.dispatchedTo
                                            || ticketMeta?.dispatchedTo
                                            || toolRes.dispatched_to
                                            || (effectiveStatus === 'approved'
                                                ? (isHumanReviewTicket
                                                    ? 'Reviewer & Manager (Review Queue)'
                                                    : 'Site Safety Manager')
                                                : undefined)

                                        return (
                                            <div
                                                data-testid={`ticket-approval-gate-${ticketId}`}
                                                className="mt-4 rounded-xl border border-amber-300 bg-linear-to-r from-amber-50 to-orange-50 p-4 shadow-sm"
                                            >
                                                <div className="flex items-center justify-between">
                                                    <div className="flex items-center gap-2">
                                                        <span className="flex h-6 w-6 items-center justify-center rounded-md bg-amber-600 text-white font-bold text-xs">
                                                            <ShieldAlert size={14} />
                                                        </span>
                                                        <div>
                                                            <h4 className="text-xs font-bold uppercase tracking-wider text-amber-950">
                                                                {isHumanReviewTicket
                                                                    ? 'Human Approval Gate (Excel Feature 4.8) — Low-Confidence Human Review'
                                                                    : 'Human Approval Gate (Excel Feature 4.8)'}
                                                            </h4>
                                                            <p className="text-xs text-amber-800">
                                                                {isHumanReviewTicket
                                                                    ? 'Low-confidence detection flagged. Approve to dispatch with evidence image to Reviewer & Manager Review Queue, or Reject to dismiss.'
                                                                    : 'AI Agent proposed a safety remediation ticket. Manager review and explicit approval required.'}
                                                            </p>
                                                        </div>
                                                    </div>
                                                    <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-bold tracking-wide uppercase ${
                                                        effectiveStatus === 'approved'
                                                            ? 'bg-emerald-100 text-emerald-800 border border-emerald-300'
                                                            : effectiveStatus === 'rejected'
                                                            ? 'bg-red-100 text-red-800 border border-red-300'
                                                            : 'bg-amber-200/90 text-amber-900 border border-amber-300'
                                                    }`}>
                                                        {effectiveStatus === 'approved'
                                                            ? 'APPROVED'
                                                            : effectiveStatus === 'rejected'
                                                            ? 'REJECTED'
                                                            : 'PROPOSED'}
                                                    </span>
                                                </div>

                                                <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-amber-200/60 pt-3">
                                                    <div className="text-xs text-slate-700">
                                                        <span className="font-semibold text-slate-800">Ticket Ref:</span>{' '}
                                                        <code className="rounded bg-amber-100/90 px-1.5 py-0.5 font-mono font-bold text-amber-900">
                                                            {ticketCode}
                                                        </code>
                                                        <span className="ml-2.5 font-semibold text-red-600">
                                                            • Priority: {ticketPriority}
                                                        </span>
                                                        {effectiveStatus === 'approved' && (approverLabel || dispatchedToLabel) && (
                                                            <div className="mt-1 space-y-0.5 text-[11px] font-medium text-emerald-700">
                                                                {approverLabel && (
                                                                    <div>
                                                                        ✓ Approved by {approverLabel}{approvedTimeLabel ? ` at ${approvedTimeLabel}` : ''}
                                                                    </div>
                                                                )}
                                                                {dispatchedToLabel && (
                                                                    <div
                                                                        data-testid={`ticket-dispatched-to-${ticketId}`}
                                                                        className="text-emerald-800"
                                                                    >
                                                                        Passed / Dispatched to:{' '}
                                                                        <span className="font-semibold">{dispatchedToLabel}</span>
                                                                    </div>
                                                                )}
                                                            </div>
                                                        )}
                                                        {effectiveStatus === 'rejected' && approverLabel && (
                                                            <div className="mt-1 text-[11px] font-medium text-red-700">
                                                                Rejected by {approverLabel}{approvedTimeLabel ? ` at ${approvedTimeLabel}` : ''}
                                                            </div>
                                                        )}
                                                        {currentTicket?.error && !isDecided && (
                                                            <div role="alert" className="mt-1 text-[11px] font-medium text-red-700">
                                                                {currentTicket.error}
                                                            </div>
                                                        )}
                                                        {!canActOnThisTicket && !currentTicket?.error && !isDecided && (
                                                            <div className="mt-1 text-[11px] text-amber-800">
                                                                {isHumanReviewTicket
                                                                    ? 'Field User, Manager, or Admin role required to act on this human review ticket.'
                                                                    : 'Manager or Admin role required for final ticket approval.'}
                                                            </div>
                                                        )}
                                                    </div>

                                                    <div className="flex items-center gap-2">
                                                        {effectiveStatus === 'approved' ? (
                                                            <span
                                                                aria-disabled="true"
                                                                className="flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white shadow-xs select-none"
                                                            >
                                                                <CheckCircle2 size={13} />
                                                                {isHumanReviewTicket
                                                                    ? 'Sent to Review Queue for Verification'
                                                                    : 'Ticket Activated & Dispatched'}
                                                            </span>
                                                        ) : effectiveStatus === 'rejected' ? (
                                                            <span
                                                                aria-disabled="true"
                                                                className="rounded-lg bg-slate-200 px-3 py-1.5 text-xs font-bold text-slate-600 select-none"
                                                            >
                                                                {isHumanReviewTicket
                                                                    ? 'Rejected — Not Sent to Review Queue'
                                                                    : 'Dismissed by Manager'}
                                                            </span>
                                                        ) : (
                                                            <>
                                                                <button
                                                                    type="button"
                                                                    onClick={() => handleApproveTicket(ticketId, ticketType)}
                                                                    disabled={currentTicket?.loading || !canActOnThisTicket || isDecided}
                                                                    className="flex items-center gap-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 disabled:cursor-not-allowed px-3.5 py-1.5 text-xs font-bold text-white shadow-xs transition cursor-pointer"
                                                                >
                                                                    <Check size={13} />
                                                                    {currentTicket?.loading
                                                                        ? 'Approving...'
                                                                        : isHumanReviewTicket
                                                                        ? 'Approve for Review'
                                                                        : 'Approve Ticket'}
                                                                </button>
                                                                <button
                                                                    type="button"
                                                                    onClick={() => handleRejectTicket(ticketId, ticketType)}
                                                                    disabled={currentTicket?.loading || !canActOnThisTicket || isDecided}
                                                                    className="rounded-lg border border-slate-300 bg-white hover:bg-slate-100 disabled:opacity-50 disabled:cursor-not-allowed px-3 py-1.5 text-xs font-medium text-slate-700 transition cursor-pointer"
                                                                >
                                                                    Reject
                                                                </button>
                                                            </>
                                                        )}
                                                    </div>
                                                </div>
                                            </div>
                                        )
                                    })()}
                                    </>
                                )

                                return (
                                    <div
                                        key={message.id}
                                        className={`group flex gap-3.5 ${
                                            isUser
                                                ? 'flex-row-reverse items-start'
                                                : `items-start ${hasNextUserTurn ? 'pb-4' : ''}`
                                        }`}
                                    >
                                        {message.role === 'assistant' ? (
                                            <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-[#1A73E8] via-[#6C47FF] to-[#0D9488] text-white shadow-xs">
                                                <Sparkles size={15} />
                                            </div>
                                        ) : (
                                            <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#D3E3FD] text-[#041E49]">
                                                <User size={15} />
                                            </div>
                                        )}

                                        <div
                                            className={`min-w-0 ${
                                                message.role === 'assistant'
                                                    ? 'flex-1 max-w-[75%] py-0.5 text-slate-800'
                                                    : isEditingThis
                                                      ? 'min-w-0 w-full max-w-[75%]'
                                                      : 'min-w-0 flex max-w-[75%] flex-col items-end'
                                            }`}
                                        >
                                            {isUser && !isEditingThis ? (
                                                <div className="flex max-w-full items-start gap-2">
                                                    <div
                                                        className={`mt-1.5 flex shrink-0 items-center gap-0.5 transition-opacity ${
                                                            isCopied
                                                                ? 'opacity-100'
                                                                : 'opacity-0 group-hover:opacity-100 focus-within:opacity-100'
                                                        }`}
                                                    >
                                                        <button
                                                            type="button"
                                                            aria-label="Edit message"
                                                            title="Edit"
                                                            disabled={isStreaming}
                                                            onClick={() => {
                                                                setEditingMessageId(message.id)
                                                                setEditingDraft(message.content || '')
                                                            }}
                                                            className="rounded-full p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 disabled:opacity-40 cursor-pointer"
                                                        >
                                                            <Pencil size={13} />
                                                        </button>
                                                        <button
                                                            type="button"
                                                            aria-label="Copy message"
                                                            title={isCopied ? 'Copied' : 'Copy'}
                                                            onClick={() =>
                                                                void handleCopyMessage(
                                                                    message.id,
                                                                    message.content || '',
                                                                )
                                                            }
                                                            className="rounded-full p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 cursor-pointer"
                                                        >
                                                            {isCopied ? (
                                                                <Check size={13} className="text-emerald-600" />
                                                            ) : (
                                                                <Copy size={13} />
                                                            )}
                                                        </button>
                                                    </div>

                                                    <div className="min-w-0 w-fit max-w-full rounded-[24px] rounded-tr-md bg-[#E9EEF6] px-4 py-3 text-left text-slate-900 shadow-2xs">
                                                        {messageBody}
                                                    </div>
                                                </div>
                                            ) : (
                                                messageBody
                                            )}
                                    {!isUser &&
                                        !isWelcomeAssistant &&
                                        !message.isStreamingMessage &&
                                        Boolean(message.content?.trim()) && (
                                            <div className="mt-3 flex items-center gap-1.5 text-slate-500">
                                                <button
                                                    type="button"
                                                    aria-label="Retry response"
                                                    title="Retry"
                                                    disabled={isStreaming || prevUserIndex < 0}
                                                    onClick={() => {
                                                        if (prevUserIndex < 0) return
                                                        const prevUser = messages[prevUserIndex]
                                                        if (!prevUser?.content?.trim()) return
                                                        void sendMessage(prevUser.content, {
                                                            truncateAtIndex: prevUserIndex,
                                                        })
                                                    }}
                                                    className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 disabled:opacity-40 cursor-pointer"
                                                >
                                                    <RotateCcw size={13} />
                                                    <span>Retry</span>
                                                </button>
                                                <button
                                                    type="button"
                                                    aria-label="Copy response"
                                                    title={isCopied ? 'Copied' : 'Copy'}
                                                    onClick={() =>
                                                        void handleCopyMessage(
                                                            message.id,
                                                            message.content || '',
                                                        )
                                                    }
                                                    className="inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium text-slate-500 transition hover:bg-slate-100 hover:text-slate-800 cursor-pointer"
                                                >
                                                    {isCopied ? (
                                                        <>
                                                            <Check size={13} className="text-emerald-600" />
                                                            <span className="text-emerald-600">Copied</span>
                                                        </>
                                                    ) : (
                                                        <>
                                                            <Copy size={13} />
                                                            <span>Copy</span>
                                                        </>
                                                    )}
                                                </button>
                                            </div>
                                        )}
                                </div>
                            </div>
                            )
                        })}

                        {isStreaming && (
                            <div className="flex items-center gap-2 text-sm text-blue-600">
                                <LoaderCircle
                                    size={17}
                                    className="animate-spin"
                                />
                                SiteSense AI Agent is reasoning…
                            </div>
                        )}

                            <div ref={bottomRef} />
                        </div>
                    </div>

                    {/* Gemini-style Full-Width Pill Composer */}
                    <div className="shrink-0 bg-white px-4 pb-4 pt-2 sm:px-6">
                        <div className="w-full">
                            <div className="rounded-[28px] border border-slate-200/90 bg-[#F0F4F9]/85 p-3.5 transition-all focus-within:border-blue-400 focus-within:bg-white focus-within:shadow-md">
                                {attachments.length > 0 && (
                                    <div className="mb-3 flex flex-wrap gap-2.5">
                                        {attachments.map(attachment => (
                                            <div
                                                key={attachment.id}
                                                className="relative h-20 w-24 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs"
                                            >
                                                <button
                                                    type="button"
                                                    onClick={() => {
                                                        const gallery = buildChatLightboxGallery(attachments)
                                                        const clickedIdx = Math.max(
                                                            0,
                                                            attachments.findIndex(att => att.id === attachment.id),
                                                        )
                                                        if (gallery.length > 0) {
                                                            setLightboxState({
                                                                images: gallery,
                                                                index: clickedIdx,
                                                            })
                                                        }
                                                    }}
                                                    aria-label={`Enlarge ${attachment.name}`}
                                                    title={`Click to enlarge ${attachment.name}`}
                                                    className="group relative block h-full w-full cursor-zoom-in overflow-hidden text-left"
                                                >
                                                    {attachment.type === 'video' ? (
                                                        <div className="relative flex h-full w-full items-center justify-center bg-slate-900">
                                                            <video
                                                                src={attachment.previewUrl}
                                                                className="h-full w-full object-cover opacity-75 transition duration-200 group-hover:scale-105"
                                                                muted
                                                            />
                                                            <span className="absolute bottom-1 left-1 flex items-center gap-0.5 rounded bg-black/75 px-1 py-0.5 text-[9px] font-semibold text-white">
                                                                <Film size={10} /> Video
                                                            </span>
                                                        </div>
                                                    ) : attachment.type === 'pdf' ? (
                                                        <div className="flex h-full w-full flex-col items-center justify-center bg-red-50 p-1 text-center">
                                                            <FileText size={22} className="text-red-500" />
                                                            <span className="text-[9px] font-bold uppercase text-red-600">PDF</span>
                                                            <p className="w-full truncate text-[9px] text-slate-700">{attachment.name}</p>
                                                        </div>
                                                    ) : attachment.type === 'excel' ? (
                                                        <div className="flex h-full w-full flex-col items-center justify-center bg-emerald-50 p-1 text-center">
                                                            <FileSpreadsheet size={22} className="text-emerald-600" />
                                                            <span className="text-[9px] font-bold uppercase text-emerald-700">Excel</span>
                                                            <p className="w-full truncate text-[9px] text-slate-700">{attachment.name}</p>
                                                        </div>
                                                    ) : attachment.type === 'doc' ? (
                                                        <div className="flex h-full w-full flex-col items-center justify-center bg-slate-100 p-1 text-center">
                                                            <FileText size={22} className="text-slate-600" />
                                                            <span className="text-[9px] font-bold uppercase text-slate-700">Doc</span>
                                                            <p className="w-full truncate text-[9px] text-slate-700">{attachment.name}</p>
                                                        </div>
                                                    ) : (
                                                        <img
                                                            src={attachment.previewUrl}
                                                            alt={attachment.name}
                                                            className="h-full w-full object-cover transition duration-200 group-hover:scale-105"
                                                        />
                                                    )}
                                                    <span className="absolute bottom-1 right-1 rounded bg-slate-900/75 p-0.5 text-white opacity-0 transition group-hover:opacity-100">
                                                        <Maximize2 size={10} />
                                                    </span>
                                                </button>
                                                <button
                                                    type="button"
                                                    onClick={event => {
                                                        event.stopPropagation()
                                                        removeAttachment(attachment.id)
                                                    }}
                                                    aria-label={`Remove ${attachment.name}`}
                                                    className="absolute right-1 top-1 z-10 rounded-full bg-slate-900/80 p-1 text-white transition hover:bg-slate-900"
                                                >
                                                    <X size={12} />
                                                </button>
                                            </div>
                                        ))}
                                    </div>
                                )}

                                {attachmentError && (
                                    <p role="alert" className="mb-2 text-xs text-red-600">
                                        {attachmentError}
                                    </p>
                                )}

                                <textarea
                                    value={input}
                                    onChange={event => setInput(event.target.value)}
                                    onKeyDown={event => {
                                        if (
                                            event.key === 'Enter' &&
                                            !event.shiftKey
                                        ) {
                                            event.preventDefault()
                                            void sendMessage()
                                        }
                                    }}
                                    placeholder="Ask about an inspection, safety issue or procedure…"
                                    rows={2}
                                    disabled={isStreaming}
                                    className="w-full resize-none border-0 bg-transparent px-2 py-1 text-sm text-slate-800 outline-none placeholder:text-slate-400 disabled:opacity-60"
                                />

                                <div className="mt-2 flex flex-wrap items-center justify-between gap-2 pt-1">
                                    <div className="flex flex-wrap gap-1.5">
                                        <input
                                            ref={fileInputRef}
                                            type="file"
                                            accept="image/*,video/*,application/pdf,.docx,.doc,.xlsx,.xlsm,.xls,.csv,.tsv,.txt,.md,.json,.log,.rtf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/vnd.ms-excel,text/csv,text/tab-separated-values,text/plain,text/markdown,application/json"
                                            multiple
                                            className="hidden"
                                            aria-label="Choose chat files (photo, video, PDF, Excel)"
                                            onChange={event => {
                                                addFiles(event.target.files)
                                                event.currentTarget.value = ''
                                            }}
                                        />

                                        <input
                                            ref={cameraInputRef}
                                            type="file"
                                            accept="image/*"
                                            capture="environment"
                                            className="hidden"
                                            aria-label="Capture chat photo"
                                            onChange={event => {
                                                addFiles(event.target.files)
                                                event.currentTarget.value = ''
                                            }}
                                        />

                                        {/* Icon-only on mobile (label hidden below sm);
                                            aria-label keeps the accessible name. */}
                                        <button
                                            type="button"
                                            onClick={() => fileInputRef.current?.click()}
                                            disabled={isStreaming || attachments.length >= 4}
                                            className="inline-flex items-center gap-1.5 rounded-full bg-white/90 px-3 py-1.5 text-xs font-medium text-slate-700 shadow-2xs transition hover:bg-white disabled:opacity-50 max-sm:px-2.5"
                                            title="Attach photos, videos, PDFs, or Excel spreadsheets at a time"
                                            aria-label="Add Media / File (Photo, Video, PDF, Excel)"
                                        >
                                            <Paperclip size={15} className="shrink-0 text-blue-600" />
                                            <span className="max-sm:hidden">Add Media / File (Photo, Video, PDF, Excel)</span>
                                        </button>

                                        <button
                                            type="button"
                                            onClick={() => cameraInputRef.current?.click()}
                                            disabled={isStreaming || attachments.length >= 4}
                                            className="inline-flex items-center gap-1.5 rounded-full bg-white/90 px-3 py-1.5 text-xs font-medium text-slate-700 shadow-2xs transition hover:bg-white disabled:opacity-50 max-sm:px-2.5"
                                            title="Capture a photo with the camera"
                                            aria-label="Camera"
                                        >
                                            <Camera size={15} className="shrink-0 text-slate-600" />
                                            <span className="max-sm:hidden">Camera</span>
                                        </button>
                                    </div>

                                    <button
                                        type="button"
                                        onClick={() => void sendMessage()}
                                        disabled={
                                            isStreaming ||
                                            (!input.trim() && attachments.length === 0)
                                        }
                                        className="inline-flex items-center gap-1.5 rounded-full bg-[#1A73E8] px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40"
                                    >
                                        <Send size={14} />
                                        Send
                                    </button>
                                </div>
                            </div>

                            <p className="mt-2 text-center text-[11px] text-slate-400">
                                Attach up to 4 files at a time (photos, videos, PDFs, Excel sheets) · Up to 50 MB each
                            </p>
                        </div>
                    </div>
                </section>

                {/* Right-side Retrieved Document & PDF Reader (only rendered when Supervisor/Admin clicks a citation PDF) */}
                {selectedCitation && canOpenCitedPdf && (
                    <aside
                        aria-label="Citation details"
                        className="flex min-h-[520px] xl:min-h-0 flex-col overflow-hidden rounded-3xl border border-slate-200/80 bg-white shadow-xs"
                    >
                        <div className="flex items-start justify-between gap-2 border-b border-slate-100 px-4 py-3.5">
                            <div className="min-w-0 flex-1">
                                <div className="flex flex-wrap items-center gap-1.5">
                                    <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-emerald-700">
                                        {selectedCitation.sourceType === 'document'
                                            ? 'Uploaded Doc (30d)'
                                            : selectedCitation.sourceType === 'chat_attachment'
                                            ? 'Attached PDF'
                                            : 'Policy PDF'}
                                    </span>
                                    {selectedCitation.page && (
                                        <span className="rounded-full bg-blue-50 border border-blue-200 px-2 py-0.5 text-[10px] font-semibold text-blue-700">
                                            Page {selectedCitation.page}
                                        </span>
                                    )}
                                </div>
                                <h3 className="mt-1.5 truncate text-sm font-bold text-slate-900" title={selectedCitation.documentTitle || selectedCitation.title}>
                                    {selectedCitation.documentTitle || selectedCitation.sourceFile || selectedCitation.title}
                                </h3>
                                <p className="truncate text-[11px] font-medium text-slate-500" title={selectedCitation.source}>
                                    {selectedCitation.source}
                                </p>
                            </div>
                            <div className="flex shrink-0 items-center gap-1">
                                {citationPdfUrl && (
                                    <a
                                        href={`${citationPdfUrl}${selectedCitation.page ? `#page=${selectedCitation.page}` : ''}`}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                        className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-blue-700 transition"
                                        title="Open PDF in new tab"
                                    >
                                        <ExternalLink size={16} />
                                    </a>
                                )}
                                <button
                                    type="button"
                                    aria-label="Close citation details"
                                    onClick={() => {
                                        setSelectedCitation(null)
                                        setCitedDocumentsPanel([])
                                    }}
                                    className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-700 cursor-pointer transition"
                                    title="Close document reader"
                                >
                                    <X size={17} />
                                </button>
                            </div>
                        </div>

                        {citedDocumentsPanel.length > 1 && (
                            <div className="border-b border-slate-100 bg-slate-50/70 px-3 py-2">
                                <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                                    Retrieved Documents ({citedDocumentsPanel.length})
                                </p>
                                <div className="flex flex-wrap gap-1.5">
                                    {citedDocumentsPanel.map(docCite => {
                                        const isCurrent =
                                            docCite.id === selectedCitation.id &&
                                            docCite.source === selectedCitation.source
                                        const label = docCite.documentTitle || docCite.sourceFile || docCite.title
                                        return (
                                            <button
                                                key={`${docCite.id}-${docCite.source}`}
                                                type="button"
                                                onClick={() => setSelectedCitation(docCite)}
                                                className={`inline-flex max-w-full items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-medium transition cursor-pointer ${
                                                    isCurrent
                                                        ? 'border-blue-500 bg-blue-600 text-white'
                                                        : 'border-slate-200 bg-white text-slate-700 hover:border-blue-300 hover:bg-blue-50'
                                                }`}
                                                title={docCite.source}
                                            >
                                                <FileText size={11} className="shrink-0" />
                                                <span className="truncate max-w-[165px]">{label}</span>
                                                {docCite.page ? (
                                                    <span className="opacity-80">p.{docCite.page}</span>
                                                ) : null}
                                            </button>
                                        )
                                    })}
                                </div>
                            </div>
                        )}

                        <div className="flex min-h-0 flex-1 flex-col bg-slate-100/70 p-3">
                            {citationPdfLoading ? (
                                <div className="flex flex-1 flex-col items-center justify-center rounded-xl border border-slate-200 bg-white p-6 text-center">
                                    <LoaderCircle size={26} className="animate-spin text-blue-600" />
                                    <p className="mt-2.5 text-xs font-medium text-slate-600">
                                        Opening PDF document…
                                    </p>
                                </div>
                            ) : citationPdfUrl ? (
                                <iframe
                                    src={`${citationPdfUrl}${selectedCitation.page ? `#page=${selectedCitation.page}` : ''}`}
                                    title={`PDF viewer for ${selectedCitation.documentTitle || selectedCitation.sourceFile || 'Cited PDF Document'}`}
                                    className="h-full min-h-[460px] w-full flex-1 rounded-xl border border-slate-200 bg-white shadow-2xs"
                                />
                            ) : (
                                <div className="flex-1 overflow-y-auto rounded-xl border border-slate-200 bg-white p-4">
                                    {citationPdfError && (
                                        <p className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] font-medium text-amber-800">
                                            {citationPdfError}
                                        </p>
                                    )}
                                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs leading-relaxed text-slate-800">
                                        <p className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                                            Matched Passage ({selectedCitation.title})
                                        </p>
                                        <p className="italic">"{selectedCitation.excerpt}"</p>
                                    </div>
                                    {citationFallbackText && (
                                        <div className="mt-3 whitespace-pre-wrap text-xs leading-relaxed text-slate-700">
                                            {citationFallbackText}
                                        </div>
                                    )}
                                </div>
                            )}
                        </div>
                    </aside>
                )}
            </div>

            <ImageLightboxModal
                images={lightboxState?.images || []}
                currentIndex={lightboxState?.index ?? 0}
                isOpen={Boolean(lightboxState && lightboxState.images.length > 0)}
                onClose={() => setLightboxState(null)}
                onChangeIndex={index =>
                    setLightboxState(prev => (prev ? { ...prev, index } : null))
                }
            />
        </div>
    )
}

export default ChatPage
