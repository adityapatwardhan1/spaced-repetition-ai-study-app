import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { ConceptTable } from '@/components/ConceptTable'
import { StatsPanel } from '@/components/StatsPanel'
import { UploadPanel } from '@/components/UploadPanel'
import { Badge, ErrorNote, Loading, Modal } from '@/components/ui'
import { api } from '@/lib/api'
import { MODE_LABELS } from '@/lib/format'
import type { BankMode, SessionMode } from '@/lib/types'

type Tab = 'concepts' | 'sources' | 'stats'

const MODE_BLURBS: Record<SessionMode, string> = {
  flashcards: 'Flip and self-rate. Reuses your card bank unless you ask to regenerate.',
  quiz: 'Mixed questions from your bank, freshly generated, or half-and-half.',
  match: 'Pair terms with definitions against the clock.',
  learn: 'One concept at a time, graded by an LLM until it sticks.',
}

const QUIZ_BANK_OPTIONS: { value: BankMode; label: string; hint: string }[] = [
  { value: 'bank', label: 'From bank', hint: 'Random questions already in the set' },
  { value: 'mixed', label: 'Half new', hint: 'Half bank, half generated (appended)' },
  { value: 'fresh', label: 'All new', hint: 'Generate everything and append to the bank' },
]

function StartSessionDialog({
  studySetId,
  mode,
  conceptIds,
  onClose,
}: {
  studySetId: string
  mode: SessionMode
  conceptIds: string[]
  onClose: () => void
}) {
  const navigate = useNavigate()
  const [size, setSize] = useState(mode === 'quiz' ? 20 : mode === 'match' ? 8 : 10)
  const [includeNotes, setIncludeNotes] = useState(true)
  const [bankMode, setBankMode] = useState<BankMode>('bank')
  const [regenerate, setRegenerate] = useState(false)

  const start = useMutation({
    mutationFn: () =>
      api.startSession(studySetId, {
        mode,
        size,
        include_notes: includeNotes,
        concept_ids: conceptIds.length > 0 ? conceptIds : undefined,
        bank_mode: mode === 'quiz' ? bankMode : mode === 'flashcards' ? 'bank' : undefined,
        regenerate: mode === 'flashcards' ? regenerate : undefined,
      }),
    onSuccess: (session) => navigate(`/sessions/${session.id}`),
  })

  const willGenerate =
    (mode === 'flashcards' && regenerate) ||
    (mode === 'quiz' && bankMode !== 'bank') ||
    mode === 'match' ||
    mode === 'learn'

  return (
    <Modal title={`Start ${MODE_LABELS[mode]}`} onClose={onClose}>
      <p className="mb-4 text-sm text-muted">{MODE_BLURBS[mode]}</p>

      <div className="space-y-3">
        <div>
          <label htmlFor="size" className="mb-1 block text-xs font-medium text-muted">
            {mode === 'match' ? 'Pairs' : 'Questions'}: {size}
          </label>
          <input
            id="size"
            type="range"
            min={mode === 'match' ? 6 : 5}
            max={mode === 'match' ? 10 : 30}
            value={size}
            onChange={(e) => setSize(Number(e.target.value))}
            className="w-full"
            style={{ accentColor: 'var(--accent)' }}
          />
        </div>

        {mode === 'quiz' && (
          <fieldset className="space-y-2">
            <legend className="text-xs font-medium text-muted">Question source</legend>
            {QUIZ_BANK_OPTIONS.map((opt) => (
              <label key={opt.value} className="flex cursor-pointer items-start gap-2 text-sm">
                <input
                  type="radio"
                  name="bank_mode"
                  checked={bankMode === opt.value}
                  onChange={() => setBankMode(opt.value)}
                  style={{ accentColor: 'var(--accent)' }}
                />
                <span>
                  <span className="font-medium">{opt.label}</span>
                  <span className="block text-xs text-subtle">{opt.hint}</span>
                </span>
              </label>
            ))}
          </fieldset>
        )}

        {mode === 'flashcards' && (
          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={regenerate}
              onChange={(e) => setRegenerate(e.target.checked)}
              style={{ accentColor: 'var(--accent)' }}
            />
            Regenerate new flashcards (append to the bank)
          </label>
        )}

        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={includeNotes}
            onChange={(e) => setIncludeNotes(e.target.checked)}
            style={{ accentColor: 'var(--accent)' }}
          />
          Draw on my notes as well as course material
        </label>

        {conceptIds.length > 0 ? (
          <p className="text-xs text-muted">
            Restricted to the {conceptIds.length} concept
            {conceptIds.length === 1 ? '' : 's'} you selected.
          </p>
        ) : (
          <p className="text-xs text-subtle">
            Concepts are chosen for you: overdue ones first, then new ones, then whatever you
            know least well.
          </p>
        )}

        {start.isError && <ErrorNote error={start.error} />}

        <button
          type="button"
          className="btn btn-primary w-full"
          disabled={start.isPending}
          onClick={() => start.mutate()}
        >
          {start.isPending ? 'Preparing questions…' : 'Start'}
        </button>
        {start.isPending && willGenerate && (
          <p className="text-center text-xs text-subtle">
            New questions are written on demand, which can take a few seconds.
          </p>
        )}
      </div>
    </Modal>
  )
}

export function StudySetDetail() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [tab, setTab] = useState<Tab>('concepts')
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const [startMode, setStartMode] = useState<SessionMode | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)

  const detail = useQuery({
    queryKey: ['study-set', id],
    queryFn: () => api.getStudySet(id),
  })

  const ingesting =
    detail.data?.sources.some((s) =>
      ['pending', 'parsing', 'embedding', 'extracting'].includes(s.status),
    ) ?? false

  const concepts = useQuery({
    queryKey: ['concepts', id],
    queryFn: () => api.listConcepts(id),
    // Concepts appear as extraction progresses, so follow along while it runs.
    refetchInterval: ingesting ? 3000 : false,
  })

  const remove = useMutation({
    mutationFn: () => api.deleteStudySet(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['study-sets'] })
      navigate('/')
    },
  })

  if (detail.isLoading) return <Loading label="Loading study set" />
  if (detail.error) return <ErrorNote error={detail.error} onRetry={detail.refetch} />
  if (!detail.data) return null

  const set = detail.data
  const activeConcepts = concepts.data?.filter((c) => c.is_active) ?? []
  const dueCount = activeConcepts.filter((c) => c.is_due).length
  const canStudy = activeConcepts.length > 0

  return (
    <div className="space-y-5">
      <div>
        <Link to="/" className="text-xs text-muted hover:underline">
          ← All study sets
        </Link>
        <div className="mt-2 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-xl">{set.name}</h1>
            {set.description && <p className="text-sm text-muted">{set.description}</p>}
            <div className="mt-2 flex flex-wrap gap-2">
              <Badge>{set.sources.length} sources</Badge>
              <Badge>{activeConcepts.length} concepts</Badge>
              {dueCount > 0 && <Badge tone="accent">{dueCount} due</Badge>}
            </div>
          </div>
          <button
            type="button"
            className="btn btn-danger text-xs"
            onClick={() => setConfirmDelete(true)}
          >
            Delete set
          </button>
        </div>
      </div>

      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {(['flashcards', 'quiz', 'match', 'learn'] as const).map((mode) => (
          <button
            key={mode}
            type="button"
            className="card p-3 text-left transition enabled:hover:brightness-110 disabled:opacity-50"
            disabled={!canStudy}
            onClick={() => setStartMode(mode)}
            title={canStudy ? MODE_BLURBS[mode] : 'Add a source first'}
          >
            <p className="font-medium">{MODE_LABELS[mode]}</p>
            <p className="mt-0.5 line-clamp-2 text-xs text-subtle">{MODE_BLURBS[mode]}</p>
          </button>
        ))}
      </div>

      {!canStudy && (
        <p className="text-xs text-muted">
          {ingesting
            ? 'Still processing your sources. Study modes unlock as soon as concepts are extracted.'
            : 'Upload a source below to unlock the study modes.'}
        </p>
      )}

      <div className="flex gap-1 border-b" style={{ borderColor: 'var(--border)' }}>
        {(
          [
            ['concepts', `Concepts${activeConcepts.length ? ` (${activeConcepts.length})` : ''}`],
            ['sources', `Sources (${set.sources.length})`],
            ['stats', 'Progress'],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className="-mb-px border-b-2 px-3 py-2 text-sm transition"
            style={{
              borderColor: tab === key ? 'var(--accent)' : 'transparent',
              color: tab === key ? 'var(--fg)' : 'var(--fg-muted)',
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'concepts' &&
        (concepts.isLoading ? (
          <Loading label="Loading concepts" />
        ) : (
          <ConceptTable
            concepts={concepts.data ?? []}
            studySetId={id}
            selectedIds={selectedIds}
            onSelectionChange={setSelectedIds}
          />
        ))}

      {tab === 'sources' && <UploadPanel studySetId={id} />}

      {tab === 'stats' && <StatsPanel studySetId={id} />}

      {startMode && (
        <StartSessionDialog
          studySetId={id}
          mode={startMode}
          conceptIds={selectedIds}
          onClose={() => setStartMode(null)}
        />
      )}

      {confirmDelete && (
        <Modal title="Delete this study set?" onClose={() => setConfirmDelete(false)}>
          <p className="mb-4 text-sm text-muted">
            This removes {set.name}, its {set.sources.length} source
            {set.sources.length === 1 ? '' : 's'}, every concept, and all your review history.
            This cannot be undone.
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              className="btn flex-1"
              onClick={() => setConfirmDelete(false)}
            >
              Keep it
            </button>
            <button
              type="button"
              className="btn btn-danger flex-1"
              disabled={remove.isPending}
              onClick={() => remove.mutate()}
            >
              {remove.isPending ? 'Deleting…' : 'Delete'}
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}
