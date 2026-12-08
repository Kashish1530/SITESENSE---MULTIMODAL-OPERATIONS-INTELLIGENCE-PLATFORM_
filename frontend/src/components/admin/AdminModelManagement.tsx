import { useState } from 'react'
import { CheckCircle2, Cpu, Eye, Layers, Sparkles } from 'lucide-react'

type ModelEntry = {
  id: string
  name: string
  role: string
  version: string
  status: 'Running' | 'Standby'
  threshold: number
  backend: string
  description: string
}

const DEFAULT_MODELS: ModelEntry[] = [
  {
    id: 'yolov8-ppe',
    name: 'YOLOv8 Safety & PPE Detector',
    role: 'Object Detection (PPE, Vehicles, Hazards)',
    version: 'yolov8s_v3',
    status: 'Running',
    threshold: 0.25,
    backend: 'PyTorch / Ultralytics',
    description:
      'Detects helmets, high-visibility vests, persons, safety cones, forklifts, and heavy machinery with bounding-box spatial zone checks.',
  },
  {
    id: 'resnet50-obstacle',
    name: 'ResNet-50 Obstacle Classifier',
    role: 'Walkway & Access Classification',
    version: 'resnet50_obstacles_v2',
    status: 'Running',
    threshold: 0.7,
    backend: 'TorchVision ResNet-50',
    description:
      'Runs in parallel alongside YOLO to classify walkway scenes as obstructed (obstacles) vs clear (no_obstacles).',
  },
  {
    id: 'multimodal-vqa',
    name: 'Multimodal Vision & Policy VQA',
    role: 'Grounded Visual Reasoning',
    version: 'gemini-2.0-flash / multimodal',
    status: 'Running',
    threshold: 0.65,
    backend: 'GenAI Vision Router',
    description:
      'Synthesizes YOLO detections, ResNet-50 classifications, and safety policy citations into actionable inspection answers.',
  },
  {
    id: 'rag-embeddings',
    name: 'Policy Vector Retriever (pgvector)',
    role: 'Hybrid Policy Search & Reranking',
    version: 'pgvector-hybrid-v1',
    status: 'Running',
    threshold: 0.55,
    backend: 'PostgreSQL pgvector',
    description:
      'Indexes uploaded SOP and compliance PDFs into searchable semantic + keyword chunks for grounded agent responses.',
  },
]

const STORAGE_KEY = 'sitesense_admin_models'

type AdminModelManagementProps = {
  onNavigate?: (page: string) => void
}

export default function AdminModelManagement({ onNavigate }: AdminModelManagementProps) {
  const [models, setModels] = useState<ModelEntry[]>(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY)
      if (saved) {
        const parsed = JSON.parse(saved)
        if (Array.isArray(parsed) && parsed.length > 0) return parsed
      }
    } catch {
      // ignore storage errors
    }
    return DEFAULT_MODELS
  })
  const [savedNotice, setSavedNotice] = useState('')

  function persist(next: ModelEntry[], message: string) {
    setModels(next)
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
    } catch {
      // ignore storage errors
    }
    setSavedNotice(message)
  }

  function handleThresholdChange(id: string, value: number) {
    const next = models.map((m) => (m.id === id ? { ...m, threshold: value } : m))
    persist(next, `Updated threshold for ${next.find((m) => m.id === id)?.name}`)
  }

  function handleToggleStatus(id: string) {
    const next = models.map((m) =>
      m.id === id
        ? { ...m, status: (m.status === 'Running' ? 'Standby' : 'Running') as 'Running' | 'Standby' }
        : m,
    )
    persist(next, 'Model runtime state updated')
  }

  return (
    <div className="space-y-6 pb-8">
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-indigo-100 bg-white p-6 shadow-xs">
        <div className="flex items-center gap-3.5">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-100 text-indigo-600">
            <Cpu className="h-6 w-6" />
          </div>
          <div>
            <h2 className="text-xl font-bold text-slate-900">Model Management</h2>
            <p className="text-sm text-slate-500">
              Monitor vision detectors, ResNet-50 classifiers, VLM reasoning, and RAG retrieval thresholds
            </p>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => onNavigate?.('Upload')}
            className="inline-flex items-center gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-3.5 py-2 text-xs font-semibold text-indigo-700 hover:bg-indigo-100"
          >
            <Eye className="h-4 w-4" />
            Test in Upload &amp; Vision
          </button>
          <button
            type="button"
            onClick={() => onNavigate?.('Intelligence Chat')}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            <Sparkles className="h-4 w-4" />
            Open Intelligence Chat
          </button>
        </div>
      </div>

      {savedNotice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800">
          {savedNotice}
        </div>
      )}

      <div className="grid gap-5 md:grid-cols-2">
        {models.map((model) => (
          <div
            key={model.id}
            className="flex flex-col justify-between rounded-2xl border border-indigo-100/80 bg-white p-6 shadow-xs"
          >
            <div>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <Layers className="h-4 w-4 text-indigo-600" />
                    <span className="text-xs font-bold uppercase tracking-wider text-indigo-600">
                      {model.version}
                    </span>
                  </div>
                  <h3 className="mt-1.5 text-lg font-bold text-slate-900">{model.name}</h3>
                  <p className="text-xs font-medium text-slate-500">{model.role}</p>
                </div>

                <span
                  className={`inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold ${
                    model.status === 'Running'
                      ? 'bg-emerald-100 text-emerald-700'
                      : 'bg-amber-100 text-amber-800'
                  }`}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {model.status}
                </span>
              </div>

              <p className="mt-3 text-sm leading-relaxed text-slate-600">
                {model.description}
              </p>
            </div>

            <div className="mt-5 space-y-3 border-t border-slate-100 pt-4">
              <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
                <span>Confidence Threshold</span>
                <span className="rounded-md bg-indigo-50 px-2 py-0.5 font-mono text-indigo-700">
                  {Math.round(model.threshold * 100)}%
                </span>
              </div>
              <input
                type="range"
                min={0.1}
                max={0.95}
                step={0.05}
                value={model.threshold}
                onChange={(e) => handleThresholdChange(model.id, Number(e.target.value))}
                className="w-full accent-indigo-600"
              />
              <div className="flex items-center justify-between pt-1 text-xs text-slate-500">
                <span>Runtime: {model.backend}</span>
                <button
                  type="button"
                  onClick={() => handleToggleStatus(model.id)}
                  className="font-semibold text-indigo-600 hover:text-indigo-800"
                >
                  {model.status === 'Running' ? 'Set Standby' : 'Activate'}
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
