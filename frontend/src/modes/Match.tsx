import { useMemo, useState } from 'react'

import { formatDuration } from '@/lib/format'
import type { MatchPair } from '@/lib/types'

interface MatchProps {
  pairs: MatchPair[]
  onPair: (itemId: string, definition: string) => void
  onDone: () => void
  submitting: boolean
}

function shuffle<T>(list: T[]): T[] {
  const copy = [...list]
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[copy[i], copy[j]] = [copy[j], copy[i]]
  }
  return copy
}

export function Match({ pairs, onPair, onDone, submitting }: MatchProps) {
  // The two columns are shuffled independently, so row position gives nothing away.
  const terms = useMemo(() => shuffle(pairs), [pairs])
  const definitions = useMemo(() => shuffle(pairs), [pairs])

  const [selectedTerm, setSelectedTerm] = useState<string | null>(null)
  const [matched, setMatched] = useState<Set<string>>(new Set())
  const [wrongFlash, setWrongFlash] = useState<string | null>(null)
  const [startedAt] = useState(() => Date.now())
  const [elapsed, setElapsed] = useState<number | null>(null)

  const remaining = pairs.length - matched.size
  const finished = remaining === 0

  const attempt = (termItemId: string, definitionItemId: string, definition: string) => {
    // Correct only when both halves came from the same item.
    if (termItemId === definitionItemId) {
      const next = new Set(matched)
      next.add(termItemId)
      setMatched(next)
      setSelectedTerm(null)
      onPair(termItemId, definition)
      if (next.size === pairs.length) {
        setElapsed((Date.now() - startedAt) / 1000)
      }
    } else {
      setWrongFlash(definitionItemId)
      window.setTimeout(() => setWrongFlash(null), 500)
      // A mismatch still counts as an attempt on the term the user picked.
      onPair(termItemId, definition)
      setSelectedTerm(null)
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between text-sm">
        <span className="text-muted">
          {finished ? 'All matched' : `${remaining} left`}
        </span>
        {elapsed != null && (
          <span className="text-muted">in {formatDuration(elapsed)}</span>
        )}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-2">
          <p className="text-xs uppercase tracking-wide text-subtle">Terms</p>
          {terms.map((pair) => {
            const done = matched.has(pair.item_id)
            const active = selectedTerm === pair.item_id
            return (
              <button
                key={`term-${pair.item_id}`}
                type="button"
                disabled={done}
                onClick={() => setSelectedTerm(active ? null : pair.item_id)}
                className="w-full rounded-lg border p-2.5 text-left text-sm transition disabled:opacity-40"
                style={{
                  borderColor: done
                    ? 'var(--success)'
                    : active
                      ? 'var(--accent)'
                      : 'var(--border)',
                  background: active ? 'var(--bg-inset)' : 'transparent',
                }}
              >
                {pair.term}
              </button>
            )
          })}
        </div>

        <div className="space-y-2">
          <p className="text-xs uppercase tracking-wide text-subtle">Definitions</p>
          {definitions.map((pair) => {
            const done = matched.has(pair.item_id)
            const wrong = wrongFlash === pair.item_id
            return (
              <button
                key={`def-${pair.item_id}`}
                type="button"
                disabled={done || !selectedTerm}
                onClick={() => {
                  if (selectedTerm) attempt(selectedTerm, pair.item_id, pair.definition)
                }}
                className="w-full rounded-lg border p-2.5 text-left text-sm transition disabled:opacity-40"
                style={{
                  borderColor: done
                    ? 'var(--success)'
                    : wrong
                      ? 'var(--danger)'
                      : 'var(--border)',
                }}
              >
                {pair.definition}
              </button>
            )
          })}
        </div>
      </div>

      {!selectedTerm && !finished && (
        <p className="text-center text-xs text-subtle">Pick a term, then its definition.</p>
      )}

      {finished && (
        <button
          type="button"
          className="btn btn-primary w-full"
          onClick={onDone}
          disabled={submitting}
        >
          See results
        </button>
      )}
    </div>
  )
}
