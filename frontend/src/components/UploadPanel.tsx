import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'

import { api } from '@/lib/api'
import { STATUS_LABELS, formatBytes } from '@/lib/format'
import type { Source, SourceKind } from '@/lib/types'

import { Badge, ErrorNote, ProgressBar, Spinner } from './ui'

const ACCEPT =
  '.txt,.md,.markdown,.pdf,.docx,.doc,.rtf,.odt,.odp,.ods,.png,.jpg,.jpeg,.webp'

const ACTIVE_STATUSES: Source['status'][] = ['pending', 'parsing', 'embedding', 'extracting']

function KindToggle({
  value,
  onChange,
}: {
  value: SourceKind
  onChange: (kind: SourceKind) => void
}) {
  return (
    <div className="inline-flex rounded-lg border p-0.5" style={{ borderColor: 'var(--border)' }}>
      {(['source', 'notes'] as const).map((kind) => (
        <button
          key={kind}
          type="button"
          onClick={() => onChange(kind)}
          className="rounded-md px-2.5 py-1 text-xs font-medium capitalize transition"
          style={{
            background: value === kind ? 'var(--accent)' : 'transparent',
            color: value === kind ? 'var(--accent-fg)' : 'var(--fg-muted)',
          }}
        >
          {kind === 'source' ? 'Course material' : 'My notes'}
        </button>
      ))}
    </div>
  )
}

export function UploadPanel({ studySetId }: { studySetId: string }) {
  const queryClient = useQueryClient()
  const fileInput = useRef<HTMLInputElement>(null)
  const [kind, setKind] = useState<SourceKind>('source')
  const [dragging, setDragging] = useState(false)
  const [pasteOpen, setPasteOpen] = useState(false)
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  const [notice, setNotice] = useState<string | null>(null)

  // Both queries poll themselves while ingestion is running and go quiet once
  // everything is settled, so an idle page makes no requests.
  const detail = useQuery({
    queryKey: ['study-set', studySetId],
    queryFn: () => api.getStudySet(studySetId),
    refetchInterval: (query) =>
      query.state.data?.sources.some((s) => ACTIVE_STATUSES.includes(s.status)) ? 1500 : false,
  })

  const sources = detail.data?.sources ?? []
  const hasActive = sources.some((s) => ACTIVE_STATUSES.includes(s.status))

  const jobs = useQuery({
    queryKey: ['jobs', studySetId],
    queryFn: () => api.listJobs(studySetId),
    refetchInterval: hasActive ? 1500 : false,
    enabled: hasActive,
  })

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['study-set', studySetId] })
    queryClient.invalidateQueries({ queryKey: ['jobs', studySetId] })
    queryClient.invalidateQueries({ queryKey: ['concepts', studySetId] })
    queryClient.invalidateQueries({ queryKey: ['study-sets'] })
  }

  const upload = useMutation({
    mutationFn: (files: File[]) =>
      Promise.all(files.map((file) => api.uploadSource(studySetId, file, kind))),
    onSuccess: (results) => {
      const dupes = results.filter((r) => r.duplicate).length
      setNotice(
        dupes > 0
          ? `${dupes} file${dupes === 1 ? ' was' : 's were'} already in this set and ${
              dupes === 1 ? 'was' : 'were'
            } skipped.`
          : null,
      )
      invalidate()
    },
  })

  const pasteText = useMutation({
    mutationFn: () => api.createTextSource(studySetId, { title, text, kind }),
    onSuccess: () => {
      setTitle('')
      setText('')
      setPasteOpen(false)
      invalidate()
    },
  })

  const remove = useMutation({
    mutationFn: (id: string) => api.deleteSource(id),
    onSuccess: invalidate,
  })

  const retry = useMutation({
    mutationFn: (id: string) => api.reingestSource(id),
    onSuccess: invalidate,
  })

  const activeJob = jobs.data?.find((j) => j.status === 'running' || j.status === 'pending')

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <KindToggle value={kind} onChange={setKind} />
        <button
          type="button"
          className="btn text-xs"
          onClick={() => setPasteOpen((open) => !open)}
        >
          {pasteOpen ? 'Cancel' : 'Paste text instead'}
        </button>
      </div>

      <p className="text-xs text-subtle">
        {kind === 'notes'
          ? 'Your own notes are weighted more heavily when deciding what matters and when generating questions.'
          : 'Course material: textbooks, slides, handouts.'}
      </p>

      {pasteOpen ? (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault()
            if (title.trim() && text.trim()) pasteText.mutate()
          }}
        >
          <input
            className="input"
            placeholder="Title, e.g. Lecture 4 notes"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
          />
          <textarea
            className="input font-mono text-xs"
            rows={8}
            placeholder="Paste your notes. Markdown headings are used to keep sections together."
            value={text}
            onChange={(e) => setText(e.target.value)}
            required
          />
          <button
            type="submit"
            className="btn btn-primary w-full"
            disabled={pasteText.isPending}
          >
            {pasteText.isPending ? 'Saving…' : 'Add text source'}
          </button>
          {pasteText.isError && <ErrorNote error={pasteText.error} />}
        </form>
      ) : (
        <div
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragging(false)
            const files = Array.from(e.dataTransfer.files)
            if (files.length) upload.mutate(files)
          }}
          className="rounded-xl border-2 border-dashed p-6 text-center transition"
          style={{
            borderColor: dragging ? 'var(--accent)' : 'var(--border-strong)',
            background: dragging ? 'var(--bg-inset)' : 'transparent',
          }}
        >
          <input
            ref={fileInput}
            type="file"
            multiple
            accept={ACCEPT}
            className="hidden"
            onChange={(e) => {
              const files = Array.from(e.target.files ?? [])
              if (files.length) upload.mutate(files)
              e.target.value = ''
            }}
          />
          <p className="text-sm">Drop files here</p>
          <p className="mt-1 text-xs text-subtle">
            PDF, Word, LibreOffice, RTF, Markdown, or plain text
          </p>
          <button
            type="button"
            className="btn mt-3"
            onClick={() => fileInput.current?.click()}
            disabled={upload.isPending}
          >
            {upload.isPending ? 'Uploading…' : 'Choose files'}
          </button>
        </div>
      )}

      {notice && <p className="text-xs text-muted">{notice}</p>}
      {upload.isError && <ErrorNote error={upload.error} />}

      {activeJob && (
        <div className="card p-3">
          <ProgressBar
            value={activeJob.progress}
            total={Math.max(activeJob.progress_total, 1)}
            label={activeJob.progress_message ?? 'Processing'}
          />
        </div>
      )}

      {sources.length > 0 && (
        <ul className="space-y-2">
          {sources.map((source) => (
            <li key={source.id} className="card p-3">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="truncate text-sm font-medium">
                      {source.original_filename}
                    </span>
                    <Badge tone={source.kind === 'notes' ? 'info' : 'default'}>
                      {source.kind === 'notes' ? 'notes' : 'material'}
                    </Badge>
                    {source.status === 'ready' && <Badge tone="success">ready</Badge>}
                    {source.status === 'failed' && <Badge tone="danger">failed</Badge>}
                  </div>

                  <div className="mt-1 flex flex-wrap gap-2 text-xs text-subtle">
                    <span>{formatBytes(source.byte_size)}</span>
                    {source.page_count != null && <span>{source.page_count} pages</span>}
                    {source.chunk_count > 0 && <span>{source.chunk_count} chunks</span>}
                    {ACTIVE_STATUSES.includes(source.status) && (
                      <Spinner label={STATUS_LABELS[source.status]} />
                    )}
                  </div>

                  {source.warnings.map((warning) => (
                    <p key={warning} className="mt-1.5 text-xs" style={{ color: 'var(--warning)' }}>
                      {warning}
                    </p>
                  ))}

                  {source.error_message && (
                    <p className="mt-1.5 text-xs" style={{ color: 'var(--danger)' }}>
                      {source.error_message}
                    </p>
                  )}
                </div>

                <div className="flex shrink-0 gap-1">
                  {source.status === 'failed' && (
                    <button
                      type="button"
                      className="btn px-2 py-1 text-xs"
                      onClick={() => retry.mutate(source.id)}
                      disabled={retry.isPending}
                    >
                      Retry
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-danger px-2 py-1 text-xs"
                    onClick={() => remove.mutate(source.id)}
                    disabled={remove.isPending}
                  >
                    Delete
                  </button>
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
