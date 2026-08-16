import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'

import { api } from '@/lib/api'
import { formatPercent, relativeTime } from '@/lib/format'
import type { Concept } from '@/lib/types'

import { Badge, EmptyState, MasteryBar, Modal } from './ui'

type SortKey = 'mastery' | 'name' | 'due' | 'salience'

function MergeDialog({
  concept,
  others,
  studySetId,
  onClose,
}: {
  concept: Concept
  others: Concept[]
  studySetId: string
  onClose: () => void
}) {
  const queryClient = useQueryClient()
  const [target, setTarget] = useState('')

  const merge = useMutation({
    mutationFn: () => api.mergeConcepts(concept.id, target),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['concepts', studySetId] })
      queryClient.invalidateQueries({ queryKey: ['stats', studySetId] })
      onClose()
    },
  })

  return (
    <Modal title={`Merge into "${concept.name}"`} onClose={onClose}>
      <p className="mb-3 text-sm text-muted">
        The other concept disappears and its history joins this one. The combined schedule takes
        the weaker of the two, since knowing one phrasing is not knowing the idea.
      </p>
      <select
        className="input mb-3"
        value={target}
        onChange={(e) => setTarget(e.target.value)}
        aria-label="Concept to merge"
      >
        <option value="">Choose a concept to fold in…</option>
        {others.map((other) => (
          <option key={other.id} value={other.id}>
            {other.name}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="btn btn-primary w-full"
        disabled={!target || merge.isPending}
        onClick={() => merge.mutate()}
      >
        {merge.isPending ? 'Merging…' : 'Merge'}
      </button>
      {merge.isError && (
        <p className="mt-2 text-xs" style={{ color: 'var(--danger)' }}>
          {(merge.error as Error).message}
        </p>
      )}
    </Modal>
  )
}

function ConceptRow({
  concept,
  others,
  studySetId,
  selected,
  onToggle,
}: {
  concept: Concept
  others: Concept[]
  studySetId: string
  selected: boolean
  onToggle: () => void
}) {
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [merging, setMerging] = useState(false)
  const [name, setName] = useState(concept.name)

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ['concepts', studySetId] })
    queryClient.invalidateQueries({ queryKey: ['stats', studySetId] })
  }

  const update = useMutation({
    mutationFn: (body: { name?: string; is_active?: boolean }) =>
      api.updateConcept(concept.id, body),
    onSuccess: () => {
      setEditing(false)
      invalidate()
    },
  })

  return (
    <>
      <tr
        className="border-t align-top"
        style={{ borderColor: 'var(--border)', opacity: concept.is_active ? 1 : 0.5 }}
      >
        <td className="py-2 pl-2 pr-1">
          <input
            type="checkbox"
            checked={selected}
            onChange={onToggle}
            aria-label={`Select ${concept.name}`}
            style={{ accentColor: 'var(--accent)' }}
          />
        </td>

        <td className="py-2 pr-3">
          {editing ? (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                update.mutate({ name })
              }}
              className="flex gap-1"
            >
              <input
                className="input py-1 text-xs"
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoFocus
              />
              <button type="submit" className="btn px-2 py-1 text-xs">
                Save
              </button>
            </form>
          ) : (
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  className="text-left text-sm font-medium hover:underline"
                  onClick={() => setEditing(true)}
                  title="Rename"
                >
                  {concept.name}
                </button>
                {concept.is_due && <Badge tone="accent">due</Badge>}
                {concept.reps === 0 && <Badge>new</Badge>}
                {concept.item_count === 0 && <Badge tone="warning">no questions yet</Badge>}
              </div>
              {concept.summary && (
                <p className="mt-0.5 line-clamp-2 max-w-md text-xs text-subtle">
                  {concept.summary}
                </p>
              )}
              {concept.aliases.length > 0 && (
                <p className="mt-0.5 text-xs text-subtle">
                  also: {concept.aliases.slice(0, 3).join(', ')}
                </p>
              )}
              {update.isError && (
                <p className="mt-0.5 text-xs" style={{ color: 'var(--danger)' }}>
                  {(update.error as Error).message}
                </p>
              )}
            </div>
          )}
        </td>

        <td className="py-2 pr-3">
          <MasteryBar level={concept.mastery_level} />
        </td>

        <td className="py-2 pr-3 text-xs text-muted whitespace-nowrap">
          {relativeTime(concept.last_tested_at)}
        </td>

        <td className="py-2 pr-3 text-xs whitespace-nowrap">
          <span style={{ color: concept.is_due ? 'var(--accent)' : 'var(--fg-muted)' }}>
            {concept.reps === 0 ? '—' : relativeTime(concept.due_at)}
          </span>
        </td>

        <td className="py-2 pr-3 text-xs text-muted whitespace-nowrap">
          {concept.total_attempts === 0 ? '—' : formatPercent(concept.recent_accuracy)}
        </td>

        <td className="py-2 pr-2 text-right whitespace-nowrap">
          <div className="inline-flex gap-1">
            <button
              type="button"
              className="btn px-1.5 py-0.5 text-xs"
              onClick={() => setMerging(true)}
              title="Merge another concept into this one"
            >
              Merge
            </button>
            <button
              type="button"
              className="btn px-1.5 py-0.5 text-xs"
              onClick={() => update.mutate({ is_active: !concept.is_active })}
              title={concept.is_active ? 'Stop studying this' : 'Resume studying this'}
            >
              {concept.is_active ? 'Mute' : 'Unmute'}
            </button>
          </div>
        </td>
      </tr>

      {merging && (
        <tr>
          <td colSpan={7}>
            <MergeDialog
              concept={concept}
              others={others}
              studySetId={studySetId}
              onClose={() => setMerging(false)}
            />
          </td>
        </tr>
      )}
    </>
  )
}

export function ConceptTable({
  concepts,
  studySetId,
  selectedIds,
  onSelectionChange,
}: {
  concepts: Concept[]
  studySetId: string
  selectedIds: string[]
  onSelectionChange: (ids: string[]) => void
}) {
  const [sort, setSort] = useState<SortKey>('mastery')
  const [query, setQuery] = useState('')

  const visible = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const filtered = needle
      ? concepts.filter(
          (c) =>
            c.name.toLowerCase().includes(needle) ||
            c.aliases.some((a) => a.toLowerCase().includes(needle)),
        )
      : concepts
    const sorted = [...filtered]
    if (sort === 'name') sorted.sort((a, b) => a.name.localeCompare(b.name))
    else if (sort === 'salience') sorted.sort((a, b) => b.salience - a.salience)
    else if (sort === 'due') {
      sorted.sort((a, b) => (a.due_at ?? '').localeCompare(b.due_at ?? ''))
    } else sorted.sort((a, b) => a.mastery_level - b.mastery_level)
    return sorted
  }, [concepts, query, sort])

  if (concepts.length === 0) {
    return (
      <EmptyState
        title="No concepts yet"
        description="Concepts appear once a source finishes processing. Upload something above to get started."
      />
    )
  }

  const allSelected = visible.length > 0 && visible.every((c) => selectedIds.includes(c.id))

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <input
          className="input max-w-xs"
          placeholder="Filter concepts"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <select
          className="input max-w-40"
          value={sort}
          onChange={(e) => setSort(e.target.value as SortKey)}
          aria-label="Sort concepts"
        >
          <option value="mastery">Weakest first</option>
          <option value="due">Due soonest</option>
          <option value="name">Name</option>
          <option value="salience">Most important</option>
        </select>
        {selectedIds.length > 0 && (
          <span className="text-xs text-muted">
            {selectedIds.length} selected
            <button
              type="button"
              className="ml-2 underline"
              onClick={() => onSelectionChange([])}
            >
              clear
            </button>
          </span>
        )}
      </div>

      <div className="card overflow-x-auto">
        <table className="w-full min-w-3xl text-left">
          <thead>
            <tr className="text-xs uppercase tracking-wide text-subtle">
              <th className="py-2 pl-2 pr-1 font-medium">
                <input
                  type="checkbox"
                  checked={allSelected}
                  aria-label="Select all shown"
                  onChange={() =>
                    onSelectionChange(allSelected ? [] : visible.map((c) => c.id))
                  }
                  style={{ accentColor: 'var(--accent)' }}
                />
              </th>
              <th className="py-2 pr-3 font-medium">Concept</th>
              <th className="py-2 pr-3 font-medium">Mastery</th>
              <th className="py-2 pr-3 font-medium">Last tested</th>
              <th className="py-2 pr-3 font-medium">Due</th>
              <th className="py-2 pr-3 font-medium">Accuracy</th>
              <th className="py-2 pr-2" />
            </tr>
          </thead>
          <tbody>
            {visible.map((concept) => (
              <ConceptRow
                key={concept.id}
                concept={concept}
                others={concepts.filter((c) => c.id !== concept.id)}
                studySetId={studySetId}
                selected={selectedIds.includes(concept.id)}
                onToggle={() =>
                  onSelectionChange(
                    selectedIds.includes(concept.id)
                      ? selectedIds.filter((id) => id !== concept.id)
                      : [...selectedIds, concept.id],
                  )
                }
              />
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
