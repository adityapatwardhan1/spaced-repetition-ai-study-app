import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { Badge, EmptyState, ErrorNote, Loading, Modal } from '@/components/ui'
import { api } from '@/lib/api'
import { relativeTime } from '@/lib/format'

function CreateForm({ onDone }: { onDone: () => void }) {
  const queryClient = useQueryClient()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')

  const create = useMutation({
    mutationFn: () => api.createStudySet({ name, description: description || undefined }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['study-sets'] })
      onDone()
    },
  })

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (name.trim()) create.mutate()
      }}
      className="space-y-3"
    >
      <div>
        <label htmlFor="set-name" className="mb-1 block text-xs font-medium text-muted">
          Name
        </label>
        <input
          id="set-name"
          className="input"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Machine Learning 101"
          autoFocus
          required
        />
      </div>
      <div>
        <label htmlFor="set-desc" className="mb-1 block text-xs font-medium text-muted">
          Description <span className="opacity-60">(optional)</span>
        </label>
        <textarea
          id="set-desc"
          className="input"
          rows={2}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="Lecture notes and the course textbook"
        />
      </div>
      {create.isError && <ErrorNote error={create.error} />}
      <button type="submit" className="btn btn-primary w-full" disabled={create.isPending}>
        {create.isPending ? 'Creating…' : 'Create study set'}
      </button>
    </form>
  )
}

export function StudySetList() {
  const [creating, setCreating] = useState(false)
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['study-sets'],
    queryFn: api.listStudySets,
  })

  const health = useQuery({ queryKey: ['health'], queryFn: api.health, retry: false })

  if (isLoading) return <Loading label="Loading study sets" />
  if (error) return <ErrorNote error={error} onRetry={refetch} />

  return (
    <div className="space-y-5">
      {health.data && !health.data.openrouter_key_configured && (
        <div
          className="rounded-lg border p-3 text-sm"
          style={{ borderColor: 'var(--warning)', color: 'var(--warning)' }}
        >
          <p className="font-medium">No OpenRouter API key configured</p>
          <p className="mt-1 opacity-90">
            Add <code>OPENROUTER_API_KEY</code> to your <code>.env</code> and restart. Until
            then, uploads cannot be indexed and no questions can be generated.
          </p>
        </div>
      )}

      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-xl">Study sets</h1>
          <p className="text-sm text-muted">
            Group your sources and notes by subject. Concepts and schedules live inside a set.
          </p>
        </div>
        <button type="button" className="btn btn-primary" onClick={() => setCreating(true)}>
          New study set
        </button>
      </div>

      {data && data.length === 0 ? (
        <EmptyState
          title="No study sets yet"
          description="Create one, then upload a PDF, a Word or LibreOffice document, or paste your notes. Concepts get extracted automatically."
          action={
            <button type="button" className="btn btn-primary" onClick={() => setCreating(true)}>
              Create your first study set
            </button>
          }
        />
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2">
          {data?.map((set) => (
            <li key={set.id}>
              <Link
                to={`/sets/${set.id}`}
                className="card block p-4 transition hover:brightness-110"
              >
                <div className="flex items-start justify-between gap-3">
                  <h2 className="truncate font-medium">{set.name}</h2>
                  {set.due_count > 0 && <Badge tone="accent">{set.due_count} due</Badge>}
                </div>
                {set.description && (
                  <p className="mt-1 line-clamp-2 text-sm text-muted">{set.description}</p>
                )}
                <div className="mt-3 flex flex-wrap gap-3 text-xs text-subtle">
                  <span>
                    {set.source_count} source{set.source_count === 1 ? '' : 's'}
                  </span>
                  <span>
                    {set.concept_count} concept{set.concept_count === 1 ? '' : 's'}
                  </span>
                  <span>created {relativeTime(set.created_at)}</span>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      )}

      {creating && (
        <Modal title="New study set" onClose={() => setCreating(false)}>
          <CreateForm onDone={() => setCreating(false)} />
        </Modal>
      )}
    </div>
  )
}
