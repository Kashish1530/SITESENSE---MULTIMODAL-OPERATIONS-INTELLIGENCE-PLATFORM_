
import type {
    InspectionStatus,
    InspectionResult,
} from '../analytics/types'

export type FindingSeverity = 'Critical' | 'High' | 'Medium' | 'Low'

export type FindingStatus =
    | 'Open'
    | 'Action Required'
    | 'In Progress'
    | 'Resolved'
    | 'Verified'

export type CorrectiveActionStatus =
    | 'Open'
    | 'In Progress'
    | 'Completed'

export type EvidenceType = 'Photo' | 'Video' | 'Document'

export type InspectionType =
    | 'Safety'
    | 'Equipment'
    | 'Housekeeping'
    | 'Fire Safety'
    | 'Custom'

export type ChecklistQuestion = {
    id: string
    question: string
    description?: string
    required: boolean
    requiresEvidenceOnFail: boolean
}

export type InspectionTemplate = {
    id: string
    name: string
    description: string
    category: InspectionType
    estimatedMinutes: number
    isActive: boolean
    createdByUserId: string
    checklist: ChecklistQuestion[]
}

export type ChecklistAnswer = {
    questionId: string
    result: InspectionResult
    comment?: string
    evidenceIds: string[]
}

export type ObstacleClassificationSummary = {
    available?: boolean
    predicted_class?: 'obstacles' | 'no_obstacles' | string
    is_obstacle?: boolean
    confidence?: number
    probabilities?: Record<string, number>
    model_version?: string
    obstacle_frames_count?: number
    total_frames_classified?: number
    json_path?: string
}

export type InspectionEvidence = {
    id: string
    inspectionId: string
    findingId?: string
    questionId?: string
    type: EvidenceType
    fileName: string
    fileSizeLabel: string
    mimeType: string
    caption?: string
    uploadedByUserId: string
    uploadedAt: string
    previewUrl?: string
    annotatedPreviewUrl?: string
    isAnnotated?: boolean
    obstacleClassification?: ObstacleClassificationSummary | null
}

export type InspectionDetectionItem = {
    id: string
    mediaId: string
    className: string
    bbox: number[]
    confidence: number
    zone?: string | null
    frameNo?: number | null
    trackId?: number | null
    timestampSeconds?: number | null
    createdAt?: string | null
    reviewStatus?: string | null
    reviewerName?: string | null
    reviewerNotes?: string | null
    reviewedAt?: string | null
}

export type InspectionExtractionItem = {
    id: string
    mediaId: string
    fieldName: string
    value: string
    confidence: number
    status?: string
    reviewedBy?: string | null
}

export type InspectionReportData = {
    id: string
    inspectionId: string
    title?: string
    summary: string
    passRate?: number | null
    status?: string
    fileUrl?: string
    filePath?: string
    generatedAt?: string
}

export type InspectionObservation = {
    id: string
    description: string
    location: string
    reportedByUserId: string
    createdAt: string
    evidenceIds: string[]
}

export type InspectionFinding = {
    id: string
    inspectionId: string
    questionId?: string
    ruleId?: string
    ruleName?: string
    ruleStatus?: 'pass' | 'fail' | 'review' | string
    evidenceIds?: string[]
    title: string
    description: string
    location: string
    severity: FindingSeverity
    status: FindingStatus
    recommendedAction: string
    requiresCorrectiveAction: boolean
    correctiveActionId?: string
    reportedByUserId: string
    createdAt: string
    verifiedByUserId?: string
    verifiedAt?: string
}

export type CorrectiveAction = {
    id: string
    findingId: string
    inspectionId: string
    title: string
    description: string
    assignedToUserId: string
    assignedByUserId: string
    dueDate: string
    status: CorrectiveActionStatus
    completionNotes?: string
    evidenceIds: string[]
    completedAt?: string
    verifiedByUserId?: string
    verifiedAt?: string
}

export type InspectionRecord = {
    id: string
    serialNo?: number | null
    title: string
    description: string
    type: InspectionType
    templateId?: string
    siteId: string
    siteName?: string
    zone: string
    status: InspectionStatus
    passRate?: number | null
    assignedToUserId: string
    assignedByUserId: string
    createdByUserId?: string
    createdAt: string
    scheduledAt?: string
    dueDate: string
    startedAt?: string
    submittedAt?: string
    completedAt?: string
    reviewerUserId?: string
    reviewNotes?: string
    answers: ChecklistAnswer[]
    observations: InspectionObservation[]
    findingIds: string[]
    evidenceIds: string[]
    reviewStatus?: ReviewStatus
    reviewedAt?: string
}

export type ReviewStatus =
    | 'Pending'
    | 'Under Review'
    | 'Changes Requested'
    | 'Approved'