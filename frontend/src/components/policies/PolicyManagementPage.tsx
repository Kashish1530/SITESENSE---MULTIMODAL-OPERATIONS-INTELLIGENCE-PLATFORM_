import { useEffect, useState, useMemo } from 'react'
import {
  FileText,
  UploadCloud,
  CheckCircle2,
  AlertCircle,
  Search,
  BookOpen,
  Loader2,
  Building2,
  Check,
  RefreshCw,
  X,
  ShieldCheck,
  Printer,
  Download,
  Trash2,
  FileCode,
  Layers,
} from 'lucide-react'
import { getPermittedSiteIds, type DemoSite, type DemoUser } from '../../data/users'
import ScreenState, { classifyApiError, type ClassifiedApiError } from '../common/ScreenState'
import { useUiState } from '../../contexts/UiStateContext'
import {
  API_BASE_URL,
  getPoliciesApi,
  getPolicyDocumentApi,
  getStoredAccessToken,
  uploadPolicyApi,
  uploadPoliciesBatchApi,
  deletePolicyApi,
  getSitesApi,
} from '../../api/client'

type QueuedPolicyFile = {
  id: string
  file: File
  title: string
}

type Props = {
  currentUser?: DemoUser
  onNavigate?: (page: string) => void
}

export type PolicyItem = {
  id: string
  title: string
  version: string
  source_file: string
  effective_date?: string | null
  description?: string | null
  chunks_count?: number
  site_id?: string
  company_id?: string
  admin_name?: string | null
  sections_count?: number
  pages_count?: number
  file_size?: string
  blobUrl?: string
  status?: string
}

export type DocumentSection = {
  heading: string
  page: number
  text: string
}

type PolicyPageCacheEntry = {
  policies: PolicyItem[]
  sites: DemoSite[]
}

const _policyPageCache = new Map<string, PolicyPageCacheEntry>()
const _isTestMode = typeof import.meta !== 'undefined' && (import.meta as any).env?.MODE === 'test'

export default function PolicyManagementPage({ currentUser }: Props) {
  const cacheKey = currentUser?.id || 'anon'
  const cachedEntry = !_isTestMode ? _policyPageCache.get(cacheKey) : undefined
  const [policies, setPolicies] = useState<PolicyItem[]>(() => cachedEntry?.policies ?? [])
  const [sites, setSites] = useState<DemoSite[]>(() => cachedEntry?.sites ?? [])
  const [isLoading, setIsLoading] = useState(() => !cachedEntry)
  const [fetchErrorState, setFetchErrorState] = useState<ClassifiedApiError | null>(null)
  const [searchQuery, setSearchQuery] = useState('')
  const [selectedSiteFilter, setSelectedSiteFilter] = useState('all')
  const { mode: uiStateMode, resetMode } = useUiState()

  // Document Reader Modal State
  const [selectedDocForView, setSelectedDocForView] = useState<PolicyItem | null>(null)
  const [docSections, setDocSections] = useState<DocumentSection[]>([])
  const [activeViewTab, setActiveViewTab] = useState<'document' | 'pdf'>('document')
  const [modalPdfBlobUrl, setModalPdfBlobUrl] = useState<string>('')
  const [modalPdfError, setModalPdfError] = useState<string>('')
  const [downloadError, setDownloadError] = useState<string | null>(null)
  const [isDownloading, setIsDownloading] = useState(false)
  const [isLoadingDoc, setIsLoadingDoc] = useState(false)
  const [docSearchQuery, setDocSearchQuery] = useState('')

  // Delete State
  const [policyToDelete, setPolicyToDelete] = useState<PolicyItem | null>(null)
  const [isDeleting, setIsDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState<string | null>(null)
  const [toastMessage, setToastMessage] = useState<string | null>(null)

  // Upload modal state
  const [isUploadOpen, setIsUploadOpen] = useState(false)
  const [uploadSiteId, setUploadSiteId] = useState('')
  const [title, setTitle] = useState('')
  const [version, setVersion] = useState('1.0')
  const [description, setDescription] = useState('')
  const [effectiveDate, setEffectiveDate] = useState(
    new Date().toISOString().split('T')[0]
  )
  const [selectedFiles, setSelectedFiles] = useState<QueuedPolicyFile[]>([])
  const [isIngesting, setIsIngesting] = useState(false)
  const [ingestStep, setIngestStep] = useState('')
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null)

  const roleLow = (currentUser?.role || '').toLowerCase()
  const isAdmin = roleLow === 'admin'
  const isAdminRole = isAdmin || roleLow === 'super_admin'
  const canViewPdf = isAdminRole
  const canUploadPolicies = isAdminRole
  const permittedSiteIds = useMemo(() => {
    if (isAdminRole) return null
    return getPermittedSiteIds(currentUser)
  }, [currentUser, isAdminRole])
  const isPolicyVisible = (p: PolicyItem) => {
    if (!isAdminRole || (p.admin_name && p.admin_name !== currentUser?.name)) {
      return false
    }
    if (
      currentUser?.companyId &&
      p.company_id &&
      p.company_id !== currentUser.companyId
    ) {
      return false
    }
    if (
      permittedSiteIds !== null &&
      p.site_id &&
      !permittedSiteIds.includes(p.site_id)
    ) {
      return false
    }
    return true
  }
  const visiblePolicies = useMemo(
    () => policies.filter((p) => isPolicyVisible(p)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [policies, permittedSiteIds, currentUser?.companyId, isAdminRole, currentUser?.name],
  )

  // Close the reader if the effective user's permissions no longer cover it
  // (e.g. admin preview switching to a less-privileged user).
  useEffect(() => {
    if (selectedDocForView && !isPolicyVisible(selectedDocForView)) {
      setSelectedDocForView(null)
      setFetchErrorState({
        kind: 'permission_denied',
        message: 'You do not have permission to view this policy.',
      })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdminRole, currentUser?.name, selectedDocForView])

  const loadData = async () => {
    setIsLoading(true)
    setFetchErrorState(null)

    const sitesPromise = getSitesApi()
      .then((siteData) => {
        if (Array.isArray(siteData) && siteData.length > 0) {
          setSites(siteData)
          if (!uploadSiteId) setUploadSiteId(siteData[0].id)
          if (!_isTestMode) {
            const prev = _policyPageCache.get(cacheKey)
            _policyPageCache.set(cacheKey, {
              policies: prev?.policies ?? policies,
              sites: siteData,
            })
          }
        }
      })
      .catch(() => {})

    try {
      const polData = isAdminRole ? await getPoliciesApi() : []

      if (Array.isArray(polData)) {
        const mapped: PolicyItem[] = polData.map((p: any) => ({
          id: p.id,
          title: p.title,
          version: p.version || '1.0',
          source_file: p.source_file || 'policy.pdf',
          effective_date: p.effective_date || null,
          description: p.description || null,
          chunks_count: p.chunks_count ?? 0,
          sections_count: typeof p.sections_count === 'number' ? p.sections_count : undefined,
          pages_count: typeof p.pages_count === 'number' ? p.pages_count : undefined,
          file_size: p.file_path ? 'PDF Document' : '—',
          site_id: p.site_id || undefined,
          company_id: p.company_id || undefined,
          admin_name: p.admin_name ?? null,
          status: p.status || undefined,
        }))
        setPolicies(mapped)
        if (!_isTestMode) {
          const prev = _policyPageCache.get(cacheKey)
          _policyPageCache.set(cacheKey, {
            policies: mapped,
            sites: prev?.sites ?? sites,
          })
        }
      } else {
        setPolicies([])
      }
    } catch (err) {
      console.warn('Backend policy fetch failed:', err)
      setPolicies([])
      setFetchErrorState(
        classifyApiError(
          err,
          'Unable to load policy documents from the SiteSense backend.',
        ),
      )
    } finally {
      setIsLoading(false)
      void sitesPromise
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  // Open Full Document Reader
  const handleOpenDocReader = async (policy: PolicyItem) => {
    if (!isPolicyVisible(policy)) {
      setFetchErrorState({
        kind: 'permission_denied',
        message: 'You do not have permission to view this policy.',
      })
      return
    }
    setSelectedDocForView(policy)
    setDocSearchQuery('')
    setModalPdfError('')
    setDownloadError(null)
    setModalPdfBlobUrl((prev) => {
      if (prev) URL.revokeObjectURL(prev)
      return ''
    })
    setActiveViewTab(policy.blobUrl && canViewPdf ? 'pdf' : 'document')
    setIsLoadingDoc(true)
    try {
      if (canViewPdf && !policy.blobUrl) {
        const token = getStoredAccessToken()
        fetch(`${API_BASE_URL}/policies/${policy.id}/file`, {
          headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        })
          .then(async (res) => {
            if (!res.ok) {
              throw new Error(
                res.status === 403
                  ? 'Only Supervisors and Administrators can open cited PDFs.'
                  : 'Original PDF file could not be loaded.'
              )
            }
            const blob = await res.blob()
            const pdfBlob = blob.type === 'application/pdf' ? blob : new Blob([blob], { type: 'application/pdf' })
            setModalPdfBlobUrl(URL.createObjectURL(pdfBlob))
          })
          .catch((pdfErr: any) => {
            setModalPdfError(pdfErr?.message || 'Original PDF preview unavailable.')
          })
      }

      const docData = canViewPdf ? await getPolicyDocumentApi(policy.id).catch(() => null) : null
      if (docData && Array.isArray(docData.sections)) {
        setDocSections(docData.sections)
      } else {
        setDocSections([])
      }
    } catch {
      setDocSections([])
    } finally {
      setIsLoadingDoc(false)
    }
  }

  const handleDownloadDocument = async () => {
    if (!selectedDocForView) return
    if (!canViewPdf) {
      setDownloadError('Download is not permitted for your role.')
      return
    }
    if (isDownloading) return

    setIsDownloading(true)
    setDownloadError(null)
    try {
      const token = getStoredAccessToken()
      const res = await fetch(`${API_BASE_URL}/policies/${selectedDocForView.id}/file`, {
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
      })
      if (res.status === 403) {
        throw new Error('Download not permitted for this policy site or your role.')
      }
      if (res.status === 404) {
        throw new Error('Policy file is missing and could not be downloaded.')
      }
      if (!res.ok) {
        throw new Error(`Download failed (${res.status}). Please try again.`)
      }

      const blob = await res.blob()
      const filename =
        selectedDocForView.source_file.split(/[\\/]/).pop() || 'policy.pdf'
      const url = URL.createObjectURL(blob)
      try {
        const anchor = document.createElement('a')
        anchor.href = url
        anchor.download = filename
        document.body.appendChild(anchor)
        anchor.click()
        anchor.remove()
      } finally {
        URL.revokeObjectURL(url)
      }
    } catch (err: any) {
      setDownloadError(
        err?.message || 'Download failed due to a network error. Please try again.',
      )
    } finally {
      setIsDownloading(false)
    }
  }

  // Delete Policy Action (Admin only — permanently removes from Postgres, chunks, storage & cache)
  const handleDeletePolicy = async () => {
    if (!policyToDelete) return
    if (!isAdmin) {
      setDeleteError('Only administrators can delete policies.')
      return
    }
    setIsDeleting(true)
    setDeleteError(null)

    try {
      await deletePolicyApi(policyToDelete.id)

      const deletedTitle = policyToDelete.title
      const deletedId = policyToDelete.id
      setPolicies((prev) => prev.filter((p) => p.id !== deletedId))
      setToastMessage(`Policy "${deletedTitle}" was permanently deleted.`)

      if (selectedDocForView?.id === deletedId) {
        setSelectedDocForView(null)
      }
      setPolicyToDelete(null)

      await loadData()
      setTimeout(() => setToastMessage(null), 4000)
    } catch (err: any) {
      setDeleteError(err?.message || 'Failed to delete policy document from backend.')
    } finally {
      setIsDeleting(false)
    }
  }

  const derivePolicyTitleFromFile = (filename: string) =>
    filename.replace(/\.[^/.]+$/, '').replace(/[_-]+/g, ' ').trim()

  const appendPolicyFiles = (incoming: FileList | File[]) => {
    const fileArray = Array.from(incoming || [])
    if (fileArray.length === 0) return

    const rejected: string[] = []
    const validPdfs: File[] = []
    for (const f of fileArray) {
      if (!f.name.toLowerCase().endsWith('.pdf')) {
        rejected.push(f.name)
      } else {
        validPdfs.push(f)
      }
    }

    if (rejected.length > 0) {
      setUploadError(`Skipped non-PDF file(s): ${rejected.join(', ')}. Only PDF files are supported.`)
    } else {
      setUploadError(null)
    }

    if (validPdfs.length === 0) return

    setSelectedFiles((prev) => {
      const existingKeys = new Set(prev.map((q) => `${q.file.name}-${q.file.size}-${q.file.lastModified}`))
      const additions: QueuedPolicyFile[] = []
      for (const file of validPdfs) {
        const key = `${file.name}-${file.size}-${file.lastModified}`
        if (existingKeys.has(key)) continue
        existingKeys.add(key)
        additions.push({
          id: `${key}-${Math.random().toString(36).slice(2, 7)}`,
          file,
          title: derivePolicyTitleFromFile(file.name),
        })
      }
      const next = [...prev, ...additions]
      if (next.length === 1 && !title) {
        setTitle(next[0].title)
      }
      return next
    })
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      appendPolicyFiles(e.target.files)
      e.target.value = ''
    }
  }

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!canUploadPolicies) {
      setUploadError('Your role does not have permission to upload policies.')
      return
    }
    if (permittedSiteIds !== null && uploadSiteId && !permittedSiteIds.includes(uploadSiteId)) {
      setUploadError('You do not have permission to upload policies to the selected site.')
      return
    }
    if (selectedFiles.length === 0) {
      setUploadError('Please select at least one PDF file to upload.')
      return
    }
    if (selectedFiles.length === 1 && !title.trim()) {
      setUploadError('Please enter a policy title.')
      return
    }

    setIsIngesting(true)
    setUploadError(null)
    setUploadSuccess(null)

    try {
      setIngestStep(
        selectedFiles.length === 1
          ? '1. Uploading PDF to secure storage...'
          : `1. Uploading ${selectedFiles.length} PDF files to secure storage...`
      )
      await new Promise((r) => setTimeout(r, 250))

      setIngestStep('2. Extracting text, chapters & vector chunks...')
      await new Promise((r) => setTimeout(r, 250))

      setIngestStep(`3. Indexing ${selectedFiles.length} document(s) into Knowledge Base...`)

      const createdPolicies: PolicyItem[] = []
      const effVersion = version.trim() || '1.0'
      const effDesc = description.trim() || undefined

      if (selectedFiles.length === 1) {
        const single = selectedFiles[0]
        const resolvedTitle = title.trim() || single.title
        const res = await uploadPolicyApi({
          title: resolvedTitle,
          version: effVersion,
          effectiveDate,
          description: effDesc,
          file: single.file,
        })
        createdPolicies.push({
          id: res?.policy_id || String(Date.now()),
          title: resolvedTitle,
          version: effVersion,
          source_file: single.file.name,
          effective_date: effectiveDate,
          description: effDesc,
          chunks_count: res?.chunks_created ?? 0,
          pages_count: res?.pages_extracted ?? undefined,
          file_size: `${(single.file.size / 1024 / 1024).toFixed(1)} MB`,
          site_id: uploadSiteId,
          blobUrl: URL.createObjectURL(single.file),
        })
        setUploadSuccess(`Successfully indexed "${resolvedTitle}" into authoritative knowledge base.`)
      } else {
        const batchRes = await uploadPoliciesBatchApi({
          version: effVersion,
          effectiveDate,
          description: effDesc,
          items: selectedFiles.map((q) => ({
            file: q.file,
            title: q.title.trim() || derivePolicyTitleFromFile(q.file.name),
          })),
        })

        const fileByName = new Map(selectedFiles.map((q) => [q.file.name, q.file]))
        for (const item of batchRes.uploaded || []) {
          const origFile = fileByName.get(item.filename)
          createdPolicies.push({
            id: item.policy_id || `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
            title: item.title || derivePolicyTitleFromFile(item.filename || 'Policy'),
            version: effVersion,
            source_file: item.filename || 'policy.pdf',
            effective_date: effectiveDate,
            description: effDesc,
            chunks_count: item.chunks_created ?? 0,
            pages_count: item.pages_extracted ?? undefined,
            file_size: origFile ? `${(origFile.size / 1024 / 1024).toFixed(1)} MB` : '—',
            site_id: uploadSiteId,
            blobUrl: origFile ? URL.createObjectURL(origFile) : undefined,
          })
        }

        if (batchRes.failed && batchRes.failed.length > 0) {
          const failedNames = batchRes.failed.map((f) => `${f.filename} (${f.error})`).join('; ')
          setUploadError(`Some files failed: ${failedNames}`)
        }
        setUploadSuccess(
          batchRes.message ||
            `Successfully indexed ${createdPolicies.length} policy document(s) into authoritative knowledge base.`
        )
      }

      setIngestStep('4. Documents successfully indexed!')
      if (createdPolicies.length > 0) {
        const newIds = new Set(createdPolicies.map((p) => p.id))
        setPolicies((prev) => [...createdPolicies, ...prev.filter((p) => !newIds.has(p.id))])
      }

      setTimeout(() => {
        setIsUploadOpen(false)
        setTitle('')
        setDescription('')
        setSelectedFiles([])
        setUploadSuccess(null)
        loadData()
      }, 1400)
    } catch (err: any) {
      setUploadError(err.message || 'Failed to ingest policy.')
    } finally {
      setIsIngesting(false)
      setIngestStep('')
    }
  }

  const filteredPolicies = useMemo(() => {
    return visiblePolicies.filter((p) => {
      const query = searchQuery.toLowerCase().trim()
      const matchesSearch =
        !query ||
        p.title.toLowerCase().includes(query) ||
        p.source_file.toLowerCase().includes(query) ||
        (p.description && p.description.toLowerCase().includes(query)) ||
        p.version.toLowerCase().includes(query)

      const matchesSite =
        selectedSiteFilter === 'all' ||
        !p.site_id ||
        p.site_id === selectedSiteFilter

      return matchesSearch && matchesSite
    })
  }, [visiblePolicies, searchQuery, selectedSiteFilter])

  const filteredSections = useMemo(() => {
    if (!docSearchQuery.trim()) return docSections
    const q = docSearchQuery.toLowerCase()
    return docSections.filter(
      (sec) =>
        sec.heading.toLowerCase().includes(q) ||
        sec.text.toLowerCase().includes(q)
    )
  }, [docSections, docSearchQuery])

  const siteMap = useMemo(() => {
    const map = new Map<string, string>()
    sites.forEach((s) => map.set(s.id, s.name))
    return map
  }, [sites])

  const totalClauses = useMemo(() => {
    return visiblePolicies.reduce((acc, p) => acc + (p.chunks_count ?? 0), 0)
  }, [visiblePolicies])

  const activePolicyCount = useMemo(
    () => visiblePolicies.filter((p) => p.status === 'active').length,
    [visiblePolicies],
  )

  // Below lg the policies table rows restyle into stacked cards (see below).
  const mobileLabel =
    'max-lg:before:block max-lg:before:text-[11px] max-lg:before:font-semibold max-lg:before:uppercase max-lg:before:tracking-wide max-lg:before:text-slate-400 max-lg:before:content-[attr(data-label)]'

  return (
    <div className="flex h-[calc(100vh-5rem)] flex-col gap-6 overflow-hidden p-6 max-lg:h-auto max-lg:overflow-visible">
      {/* Toast Notification */}
      {toastMessage && (
        <div className="flex items-center justify-between gap-3 rounded-2xl border border-emerald-200 bg-emerald-50/90 px-4 py-3 text-xs font-medium text-emerald-800 shadow-sm">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
            <span>{toastMessage}</span>
          </div>
          <button
            onClick={() => setToastMessage(null)}
            className="text-emerald-600 hover:text-emerald-800"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* KPI Stats Cards */}
      <div className="shrink-0 grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-slate-500">
              Active Policy Documents
            </span>
            <span className="rounded-lg bg-emerald-500/10 p-2 text-emerald-600">
              <CheckCircle2 className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-slate-900">
              {activePolicyCount}
            </span>
            <span className="text-xs font-semibold text-emerald-600">
              Active
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            All uploaded compliance documents visible
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-slate-500">
              Operating Clauses Indexed
            </span>
            <span className="rounded-lg bg-blue-500/10 p-2 text-blue-600">
              <Layers className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-slate-900">
              {totalClauses}
            </span>
            <span className="text-xs font-semibold text-blue-600">
              Clauses
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Enforced across inspections & agent queries
          </p>
        </div>

        <div className="rounded-2xl border border-slate-200/80 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-slate-500">
              Facility Coverage
            </span>
            <span className="rounded-lg bg-indigo-500/10 p-2 text-indigo-600">
              <Building2 className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-slate-900">
              {sites.length}
            </span>
            <span className="text-xs font-semibold text-indigo-600">
              Facilities
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-400">
            Site-scoped & enterprise standards
          </p>
        </div>
      </div>

      {/* Uploaded Documents Table - Cleaned without Status Column */}
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-sm max-lg:flex-none max-lg:overflow-visible">
        <div className="shrink-0 border-b border-slate-100 p-5">
          <div className="flex flex-col justify-between gap-4 lg:flex-row lg:items-center">
            <div>
              <h2 className="text-base font-semibold text-slate-900">
                Authoritative Operational Documents ({filteredPolicies.length})
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                All uploaded compliance manuals indexed & accessible to supervisors and admins
                {searchQuery && (
                  <button
                    onClick={() => setSearchQuery('')}
                    className="ml-2 font-medium text-blue-600 hover:underline"
                  >
                    Clear Search Filter
                  </button>
                )}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2.5">
              <div className="relative">
                <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  placeholder="Search uploaded documents by title, filename, or topic..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm text-slate-800 outline-none transition focus:border-blue-500 sm:w-64"
                />
              </div>
              <select
                value={selectedSiteFilter}
                onChange={(e) => setSelectedSiteFilter(e.target.value)}
                className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-700 outline-none transition hover:bg-slate-50"
              >
                <option value="all">All Facilities ({sites.length})</option>
                {sites.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
              <button
                onClick={loadData}
                disabled={isLoading}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-60"
                title="Refresh policies from database"
              >
                <RefreshCw className={`h-4 w-4 ${isLoading ? 'animate-spin' : ''}`} />
                Refresh
              </button>
              {canUploadPolicies && (
                <button
                  onClick={() => setIsUploadOpen(true)}
                  className="inline-flex items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-blue-700"
                >
                  <UploadCloud className="h-4 w-4" />
                  Upload New Policy
                </button>
              )}
            </div>
          </div>
        </div>

        {uiStateMode !== 'normal' ? (
          <div className="p-6">
            <ScreenState
              kind={uiStateMode}
              title={
                uiStateMode === 'loading'
                  ? 'Indexing and loading policy handbooks...'
                  : uiStateMode === 'empty'
                    ? 'No policy documents uploaded yet'
                    : uiStateMode === 'no_results'
                      ? 'No policy documents match your search'
                      : uiStateMode === 'service_unavailable'
                        ? 'Policy knowledge service unavailable'
                        : 'Policy access permission denied'
              }
              actionLabel={
                uiStateMode === 'no_results'
                  ? 'Clear filters'
                  : uiStateMode === 'service_unavailable'
                    ? 'Retry'
                    : 'Return to live view'
              }
              onAction={() => {
                setSearchQuery('')
                setSelectedSiteFilter('all')
                resetMode()
                if (uiStateMode === 'service_unavailable') void loadData()
              }}
            />
          </div>
        ) : fetchErrorState ? (
          <div className="p-6">
            <ScreenState
              kind={fetchErrorState.kind}
              title={
                fetchErrorState.kind === 'permission_denied'
                  ? 'Permission denied for policy documents'
                  : 'Policy service unavailable'
              }
              description={fetchErrorState.message}
              actionLabel={
                fetchErrorState.kind === 'service_unavailable' ? 'Retry' : undefined
              }
              onAction={
                fetchErrorState.kind === 'service_unavailable' ? loadData : undefined
              }
            />
          </div>
        ) : isLoading && policies.length === 0 ? (
          <div className="p-6">
            <ScreenState
              kind="loading"
              title="Loading uploaded policy documents..."
              description="Fetching authoritative standards and indexed vector clauses."
            />
          </div>
        ) : filteredPolicies.length === 0 ? (
          <div className="p-6">
            <ScreenState
              kind={policies.length === 0 ? 'empty' : 'no_results'}
              title={
                policies.length === 0
                  ? 'No policy documents uploaded yet'
                  : 'No policy documents match your criteria'
              }
              description={
                searchQuery || selectedSiteFilter !== 'all'
                  ? 'Clear your search query or facility filter to view available standards.'
                  : 'Upload your company safety manual or warehouse standards using the top-right button to begin.'
              }
              actionLabel={
                searchQuery || selectedSiteFilter !== 'all' ? 'Clear filters' : undefined
              }
              onAction={
                searchQuery || selectedSiteFilter !== 'all'
                  ? () => {
                      setSearchQuery('')
                      setSelectedSiteFilter('all')
                    }
                  : undefined
              }
            />
          </div>
        ) : (
          <div className="min-h-0 flex-1 overflow-x-auto overflow-y-auto max-lg:overflow-x-visible max-lg:overflow-y-visible">
            <table className="w-full text-left text-sm text-slate-600 max-lg:block">
              <thead className="sticky top-0 z-10 bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500 shadow-[0_1px_0_0_rgb(241,245,249)] max-lg:hidden">
                <tr>
                  <th className="px-6 py-3.5">Policy Document</th>
                  <th className="px-6 py-3.5">Facility</th>
                  <th className="px-6 py-3.5">Effective Date</th>
                  <th className="px-6 py-3.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200/80 max-lg:block max-lg:space-y-3 max-lg:p-4 max-lg:divide-y-0">
                {filteredPolicies.map((policy) => {
                  const facilityName = policy.site_id
                    ? siteMap.get(policy.site_id) || policy.site_id
                    : 'Enterprise Universal'

                  return (
                    <tr
                      key={policy.id}
                      className="transition hover:bg-slate-50/80 max-lg:block max-lg:rounded-2xl max-lg:border max-lg:border-slate-200 max-lg:bg-white max-lg:p-4 max-lg:shadow-sm"
                    >
                      <td data-label="Policy Document" className={`px-6 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                        <div className="flex items-center gap-3">
                          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-blue-50 text-blue-600">
                            <FileText className="h-5 w-5" />
                          </div>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-semibold break-words text-slate-900">
                                {policy.title}
                              </span>
                              <span className="rounded-md bg-blue-50 px-2 py-0.5 text-[11px] font-semibold text-blue-700">
                                v{policy.version || '1.0'}
                              </span>
                            </div>
                            <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-xs text-slate-400">
                              <span className="font-mono break-all">{policy.source_file}</span>
                              <span>•</span>
                              <span>{policy.pages_count ? `${policy.pages_count} Pages` : '—'}</span>
                              <span>•</span>
                              <span>{policy.file_size || 'PDF'}</span>
                            </div>
                          </div>
                        </div>
                      </td>

                      <td data-label="Facility" className={`px-6 py-4 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                        <span className="inline-flex items-center gap-1.5 rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700">
                          <Building2 className="h-3.5 w-3.5 text-slate-400" />
                          {facilityName}
                        </span>
                      </td>

                      <td data-label="Effective Date" className={`px-6 py-4 text-xs text-slate-500 max-lg:block max-lg:px-0 max-lg:py-1 ${mobileLabel}`}>
                        {policy.effective_date || 'Not recorded'}
                      </td>

                      <td className="px-6 py-4 text-right max-lg:block max-lg:px-0 max-lg:py-1 max-lg:text-left">
                        <div className="flex items-center justify-end gap-2 max-lg:justify-start">
                          <button
                            onClick={() => handleOpenDocReader(policy)}
                            className="flex items-center gap-1.5 rounded-xl border border-blue-200 bg-blue-50/70 px-3 py-1.5 text-xs font-semibold text-blue-700 shadow-sm transition hover:bg-blue-600 hover:text-white"
                            title="Read the document"
                          >
                            <BookOpen className="h-3.5 w-3.5" />
                            View Document
                          </button>
                          {isAdmin && (
                            <button
                              onClick={() => setPolicyToDelete(policy)}
                              className="flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white p-2 text-xs text-slate-400 shadow-sm transition hover:border-red-200 hover:bg-red-50 hover:text-red-600"
                              title="Delete this policy document (Admin only)"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Real Document Reader Modal */}
      {selectedDocForView && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
          <div className="relative flex max-h-[92vh] w-full max-w-5xl flex-col rounded-3xl border border-slate-200 bg-white shadow-2xl">
            {/* Modal Header */}
            <div className="flex items-center justify-between border-b border-slate-100 p-6">
              <div className="flex items-center gap-3">
                <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-600 text-white shadow-md shadow-blue-500/20">
                  <BookOpen className="h-6 w-6" />
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-lg font-bold text-slate-900">
                      {selectedDocForView.title}
                    </h3>
                  </div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-3 text-xs text-slate-400">
                    <span>{selectedDocForView.source_file}</span>
                    <span>•</span>
                    <span>Version v{selectedDocForView.version}</span>
                    <span>•</span>
                    <span>Effective: {selectedDocForView.effective_date || 'Not recorded'}</span>
                    <span>•</span>
                    <span>
                      {selectedDocForView.site_id
                        ? siteMap.get(selectedDocForView.site_id) || selectedDocForView.site_id
                        : 'Enterprise Universal'}
                    </span>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2">
                {/* View Mode Toggle */}
                {(selectedDocForView.blobUrl || canViewPdf) && (
                  <div className="flex items-center rounded-xl bg-slate-100 p-1 text-xs">
                    <button
                      onClick={() => setActiveViewTab('document')}
                      className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                        activeViewTab === 'document'
                          ? 'bg-white text-blue-600 shadow-sm'
                          : 'text-slate-500 hover:text-slate-800'
                      }`}
                    >
                      <BookOpen className="h-3.5 w-3.5" />
                      Document Reading
                    </button>
                    {canViewPdf && (
                      <button
                        onClick={() => setActiveViewTab('pdf')}
                        className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium transition ${
                          activeViewTab === 'pdf'
                            ? 'bg-white text-blue-600 shadow-sm'
                            : 'text-slate-500 hover:text-slate-800'
                        }`}
                      >
                        <FileCode className="h-3.5 w-3.5" />
                        Original PDF
                      </button>
                    )}
                  </div>
                )}

                <button
                  onClick={() => window.print()}
                  className="rounded-xl border border-slate-200 p-2 text-slate-500 transition hover:bg-slate-50 hover:text-slate-700"
                  title="Print / Save Document"
                >
                  <Printer className="h-4 w-4" />
                </button>
                <button
                  onClick={() => void handleDownloadDocument()}
                  disabled={!canViewPdf || isDownloading}
                  className="rounded-xl border border-slate-200 p-2 text-slate-500 transition hover:bg-slate-50 hover:text-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
                  title={canViewPdf ? 'Download Document' : 'Download is not permitted for your role'}
                >
                  <Download className="h-4 w-4" />
                </button>
                {isAdmin && (
                  <button
                    onClick={() => setPolicyToDelete(selectedDocForView)}
                    className="rounded-xl border border-slate-200 p-2 text-slate-500 transition hover:border-red-200 hover:bg-red-50 hover:text-red-600"
                    title="Delete this policy document (Admin only)"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                )}
                <button
                  onClick={() => setSelectedDocForView(null)}
                  className="rounded-xl p-2 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
            </div>

            {downloadError && (
              <div
                role="alert"
                className="border-b border-rose-200 bg-rose-50 px-6 py-3 text-sm text-rose-800"
              >
                {downloadError}
              </div>
            )}

            {/* In-Document Search Bar (Active in Document View) */}
            {activeViewTab === 'document' && (
              <div className="border-b border-slate-100 bg-slate-50/50 px-6 py-3">
                <div className="relative">
                  <Search className="absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    type="text"
                    placeholder="Search inside this document (e.g. PPE, forklift speed, walkway clearance, hazardous storage)..."
                    value={docSearchQuery}
                    onChange={(e) => setDocSearchQuery(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 bg-white py-2 pl-10 pr-4 text-xs text-slate-800 outline-none transition focus:border-blue-500 focus:ring-2 focus:ring-blue-500/20"
                  />
                </div>
              </div>
            )}

            {/* Document Content Display */}
            <div className="flex-1 overflow-y-auto p-6 md:p-8 bg-slate-100/60">
              {activeViewTab === 'pdf' && canViewPdf ? (
                <div className="mx-auto h-[640px] max-w-4xl overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
                  {selectedDocForView.blobUrl || modalPdfBlobUrl ? (
                    <iframe
                      src={selectedDocForView.blobUrl || modalPdfBlobUrl}
                      className="h-full w-full border-0"
                      title={selectedDocForView.title}
                    />
                  ) : (
                    <div className="flex h-full items-center justify-center p-6 text-sm text-slate-500">
                      {modalPdfError || 'Loading original PDF...'}
                    </div>
                  )}
                </div>
              ) : (
                <div className="mx-auto max-w-3xl rounded-2xl border border-slate-200/90 bg-white p-8 md:p-12 shadow-sm">
                  {/* Document Header Page Badge */}
                  <div className="mb-8 border-b border-slate-100 pb-6 text-center">
                    <div className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700">
                      <ShieldCheck className="h-3.5 w-3.5" />
                      SiteSense Operations & Compliance Manual
                    </div>
                    <h2 className="mt-3 text-2xl font-extrabold text-slate-900">
                      {selectedDocForView.title}
                    </h2>
                    <p className="mt-2 text-xs text-slate-400">
                      Document Reference: {selectedDocForView.source_file} | Edition: v{selectedDocForView.version} | Published: {selectedDocForView.effective_date || 'Not recorded'}
                    </p>
                    {selectedDocForView.description && (
                      <div className="mx-auto mt-4 max-w-xl rounded-xl bg-slate-50 p-3 text-xs text-slate-600">
                        <strong>Executive Summary:</strong> {selectedDocForView.description}
                      </div>
                    )}
                  </div>

                  {/* Document Body Sections */}
                  {isLoadingDoc ? (
                    <div className="flex min-h-[220px] flex-col items-center justify-center py-12">
                      <Loader2 className="h-8 w-8 animate-spin text-blue-600" />
                      <p className="mt-3 text-xs text-slate-500">Loading document pages...</p>
                    </div>
                  ) : filteredSections.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-xs text-slate-500">
                      No passages found matching "{docSearchQuery}".
                    </div>
                  ) : (
                    <div className="space-y-8">
                      {filteredSections.map((sec, idx) => (
                        <div key={idx} className="group">
                          <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                            <h3 className="text-sm font-bold text-slate-900 group-hover:text-blue-600 transition">
                              {sec.heading}
                            </h3>
                            <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-500">
                              Page {sec.page}
                            </span>
                          </div>
                          <p className="mt-3 text-sm leading-relaxed text-slate-700 whitespace-pre-line font-serif md:text-[14px]">
                            {sec.text}
                          </p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* Modal Footer */}
            <div className="flex items-center justify-end border-t border-slate-100 p-6">
              <button
                onClick={() => setSelectedDocForView(null)}
                className="rounded-xl bg-slate-100 px-5 py-2.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-200"
              >
                Close Document
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {policyToDelete && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
          <div className="relative w-full max-w-md rounded-3xl border border-slate-200 bg-white p-6 shadow-2xl">
            <div className="flex items-center gap-3">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-red-100 text-red-600">
                <Trash2 className="h-6 w-6" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  Delete Policy Document?
                </h3>
                <p className="text-xs text-slate-400">
                  This action is permanent and restricted to Administrators.
                </p>
              </div>
            </div>

            <div className="mt-4 rounded-2xl border border-red-100 bg-red-50/60 p-4 text-xs text-slate-700">
              <p>
                Are you sure you want to delete <strong className="font-semibold text-slate-900">"{policyToDelete.title}"</strong>?
              </p>
              <p className="mt-2 text-slate-500">
                This will delete the file (<code className="rounded bg-white/80 px-1 py-0.5">{policyToDelete.source_file}</code>) and permanently purge all associated vector embeddings from PostgreSQL pgvector. AI Agent queries and automated compliance checks will no longer reference this standard.
              </p>
            </div>

            {deleteError && (
              <div className="mt-3 flex items-center gap-2 rounded-xl bg-red-50 p-3 text-xs text-red-600">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>{deleteError}</span>
              </div>
            )}

            <div className="mt-6 flex items-center justify-end gap-3">
              <button
                type="button"
                onClick={() => setPolicyToDelete(null)}
                disabled={isDeleting}
                className="rounded-xl border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleDeletePolicy}
                disabled={isDeleting}
                className="flex items-center gap-2 rounded-xl bg-red-600 px-5 py-2 text-xs font-semibold text-white shadow-md shadow-red-500/20 hover:bg-red-700 disabled:opacity-50"
              >
                {isDeleting ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Deleting...
                  </>
                ) : (
                  <>
                    <Trash2 className="h-4 w-4" />
                    Confirm & Delete
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Upload Policy Document Modal */}
      {isUploadOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
          <div className="relative max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-3xl border border-slate-200 bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-100 pb-4">
              <div className="flex items-center gap-2.5">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-blue-50 text-blue-600">
                  <UploadCloud className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900">
                    Upload & Ingest Policy Document
                  </h3>
                  <p className="text-xs text-slate-400">
                    Add standard PDF manual into PostgreSQL for compliance verification and agent retrieval.
                  </p>
                </div>
              </div>
              <button
                onClick={() => !isIngesting && setIsUploadOpen(false)}
                disabled={isIngesting}
                className="rounded-xl p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <form onSubmit={handleUploadSubmit} className="mt-5 space-y-4">
              {selectedFiles.length <= 1 && (
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">
                    Document Title *
                  </label>
                  <input
                    type="text"
                    placeholder="e.g. Warehouse Operations & Egress Policy 2026"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    disabled={isIngesting}
                    className="w-full rounded-xl border border-slate-200 bg-slate-50/50 px-3.5 py-2 text-sm text-slate-800 outline-none focus:border-blue-500 focus:bg-white"
                    required={selectedFiles.length <= 1}
                  />
                </div>
              )}

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">
                    Version
                  </label>
                  <input
                    type="text"
                    placeholder="1.0"
                    value={version}
                    onChange={(e) => setVersion(e.target.value)}
                    disabled={isIngesting}
                    className="w-full rounded-xl border border-slate-200 bg-slate-50/50 px-3.5 py-2 text-sm text-slate-800 outline-none focus:border-blue-500 focus:bg-white"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">
                    Effective Date
                  </label>
                  <input
                    type="date"
                    value={effectiveDate}
                    onChange={(e) => setEffectiveDate(e.target.value)}
                    disabled={isIngesting}
                    className="w-full rounded-xl border border-slate-200 bg-slate-50/50 px-3.5 py-2 text-sm text-slate-800 outline-none focus:border-blue-500 focus:bg-white"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Summary / Scope Description
                </label>
                <textarea
                  rows={2}
                  placeholder="Brief summary of rules and topics covered in this document..."
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  disabled={isIngesting}
                  className="w-full rounded-xl border border-slate-200 bg-slate-50/50 px-3.5 py-2 text-sm text-slate-800 outline-none focus:border-blue-500 focus:bg-white"
                />
              </div>

              {/* PDF multi-file dropzone */}
              <div>
                <div className="mb-1 flex items-center justify-between">
                  <label className="block text-xs font-semibold text-slate-700">
                    Policy Documents (PDF, multiple allowed) *
                  </label>
                  {selectedFiles.length > 0 && (
                    <button
                      type="button"
                      disabled={isIngesting}
                      onClick={() => setSelectedFiles([])}
                      className="text-[11px] font-medium text-slate-400 hover:text-red-500"
                    >
                      Clear all ({selectedFiles.length})
                    </button>
                  )}
                </div>
                <label
                  onDragOver={(e) => e.preventDefault()}
                  onDrop={(e) => {
                    e.preventDefault()
                    if (!isIngesting && e.dataTransfer.files?.length) {
                      appendPolicyFiles(e.dataTransfer.files)
                    }
                  }}
                  className={`flex flex-col items-center justify-center rounded-2xl border-2 border-dashed p-4 text-center transition cursor-pointer ${
                    selectedFiles.length > 0
                      ? 'border-emerald-500/50 bg-emerald-50/20'
                      : 'border-slate-300 bg-slate-50/50 hover:border-blue-500'
                  }`}
                >
                  <input
                    type="file"
                    multiple
                    accept=".pdf,application/pdf"
                    onChange={handleFileChange}
                    disabled={isIngesting}
                    className="hidden"
                  />
                  <div className="flex flex-col items-center">
                    <UploadCloud className="h-7 w-7 text-slate-400" />
                    <span className="mt-1.5 text-xs font-semibold text-slate-700">
                      {selectedFiles.length > 0
                        ? `${selectedFiles.length} PDF file(s) selected — click or drop to add more`
                        : 'Click to browse or drop multiple PDFs here'}
                    </span>
                    <span className="mt-0.5 text-[11px] text-slate-400">
                      Select one or many PDF manuals (up to 50 MB each)
                    </span>
                  </div>
                </label>

                {selectedFiles.length > 0 && (
                  <div className="mt-2.5 max-h-44 space-y-2 overflow-y-auto rounded-xl border border-slate-200 bg-slate-50/60 p-2.5">
                    {selectedFiles.map((item) => (
                      <div
                        key={item.id}
                        className="flex items-center gap-2 rounded-lg border border-slate-200/80 bg-white px-2.5 py-2 text-xs"
                      >
                        <Check className="h-4 w-4 shrink-0 text-emerald-600" />
                        <div className="min-w-0 flex-1">
                          {selectedFiles.length > 1 ? (
                            <input
                              type="text"
                              value={item.title}
                              onChange={(e) => {
                                const val = e.target.value
                                setSelectedFiles((prev) =>
                                  prev.map((q) => (q.id === item.id ? { ...q, title: val } : q))
                                )
                              }}
                              disabled={isIngesting}
                              placeholder="Policy title..."
                              className="w-full rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-semibold text-slate-800 outline-none focus:border-blue-500"
                            />
                          ) : (
                            <div className="truncate font-semibold text-slate-900">
                              {item.file.name}
                            </div>
                          )}
                          <div className="mt-0.5 truncate text-[11px] text-slate-400">
                            {item.file.name} • {(item.file.size / 1024 / 1024).toFixed(2)} MB
                          </div>
                        </div>
                        <button
                          type="button"
                          disabled={isIngesting}
                          aria-label={`Remove ${item.file.name}`}
                          onClick={() =>
                            setSelectedFiles((prev) => prev.filter((q) => q.id !== item.id))
                          }
                          className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Ingestion progress */}
              {isIngesting && (
                <div className="rounded-xl border border-blue-200 bg-blue-50/80 p-3.5 text-xs text-blue-800">
                  <div className="flex items-center gap-2 font-semibold">
                    <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
                    <span>Processing & Indexing Document...</span>
                  </div>
                  <div className="mt-1.5 text-blue-600 font-medium">
                    {ingestStep}
                  </div>
                </div>
              )}

              {uploadError && (
                <div className="flex items-center gap-2 rounded-xl bg-red-50 p-3 text-xs text-red-600">
                  <AlertCircle className="h-4 w-4 shrink-0" />
                  <span>{uploadError}</span>
                </div>
              )}

              {uploadSuccess && (
                <div className="flex items-center gap-2 rounded-xl bg-emerald-50 p-3 text-xs text-emerald-700">
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                  <span>{uploadSuccess}</span>
                </div>
              )}

              <div className="flex items-center justify-end gap-3 pt-2">
                <button
                  type="button"
                  onClick={() => setIsUploadOpen(false)}
                  disabled={isIngesting}
                  className="rounded-xl border border-slate-200 px-4 py-2 text-sm font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isIngesting || selectedFiles.length === 0}
                  className="flex items-center gap-2 rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 px-5 py-2 text-sm font-semibold text-white shadow-md shadow-blue-500/20 hover:from-blue-700 hover:to-indigo-700 disabled:opacity-50"
                >
                  {isIngesting ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Indexing...
                    </>
                  ) : (
                    <>
                      <UploadCloud className="h-4 w-4" />
                      {selectedFiles.length > 1
                        ? `Ingest ${selectedFiles.length} Policy Documents`
                        : 'Ingest Policy Document'}
                    </>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  )
}
