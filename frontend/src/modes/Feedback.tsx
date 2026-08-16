import { useState } from 'react'

import { Badge } from '@/components/ui'
import { formatInterval, formatPercent, masteryColor } from '@/lib/format'
import type { AttemptResult } from '@/lib/types'

function verdictTone(result: AttemptResult): {
  color: string
  label: string
} {
  if (result.is_correct) return { color: 'var(--success)', label: 'Correct' }
  if (result.score >= 0.4) return { color: 'var(--warning)', label: 'Partly right' }
  return { color: 'var(--danger)', label: 'Not quite' }
}

export function Feedback({
  result,
  onOverride,
}: {
  result: AttemptResult
  onOverride: (isCorrect: boolean) => void
}) {
  const [overridden, setOverridden] = useState(false)
  const { color, label } = verdictTone(result)
  const judged = result.grader === 'llm'
  const answerText =
    typeof result.correct_answer === 'string' ? result.correct_answer : null

  return (
    <div className="card p-4" style={{ borderColor: color }}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="font-medium" style={{ color }}>
            {label}
          </span>
          {judged && <Badge tone="info">{formatPercent(result.score)} of the rubric</Badge>}
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span style={{ color: masteryColor(result.mastery_level) }}>
            Mastery {result.previous_mastery} → {result.mastery_level}
          </span>
          {result.interval_days != null && result.interval_days > 0 && (
            <span className="text-subtle">
              next in {formatInterval(result.interval_days)}
            </span>
          )}
        </div>
      </div>

      {!result.is_correct && answerText && (
        <div className="mt-3">
          <p className="text-xs uppercase tracking-wide text-subtle">Answer</p>
          <p className="mt-0.5 text-sm">{answerText}</p>
        </div>
      )}

      {result.rationale && (
        <p className="mt-3 text-sm leading-relaxed text-muted">{result.rationale}</p>
      )}

      {result.explanation && (
        <p className="mt-3 text-sm leading-relaxed text-muted">{result.explanation}</p>
      )}

      {result.missing_points.length > 0 && (
        <div className="mt-3">
          <p className="text-xs uppercase tracking-wide text-subtle">You did not mention</p>
          <ul className="mt-1 space-y-1">
            {result.missing_points.map((point) => (
              <li key={point} className="flex gap-2 text-sm text-muted">
                <span aria-hidden style={{ color: 'var(--warning)' }}>
                  ·
                </span>
                {point}
              </li>
            ))}
          </ul>
        </div>
      )}

      {result.incorrect_claims.length > 0 && (
        <div className="mt-3">
          <p className="text-xs uppercase tracking-wide" style={{ color: 'var(--danger)' }}>
            Contradicts your material
          </p>
          <ul className="mt-1 space-y-1">
            {result.incorrect_claims.map((claim) => (
              <li key={claim} className="text-sm text-muted">
                {claim}
              </li>
            ))}
          </ul>
        </div>
      )}

      {judged && !overridden && (
        <div className="mt-4 border-t pt-3" style={{ borderColor: 'var(--border)' }}>
          <p className="mb-2 text-xs text-subtle">
            Graded by a model, so it can be wrong. Correcting it also fixes the schedule.
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              className="btn px-2 py-1 text-xs"
              onClick={() => {
                onOverride(!result.is_correct)
                setOverridden(true)
              }}
            >
              {result.is_correct ? 'I was actually wrong' : 'I was actually right'}
            </button>
          </div>
        </div>
      )}

      {overridden && (
        <p className="mt-3 text-xs" style={{ color: 'var(--accent)' }}>
          Grade updated and the schedule recalculated.
        </p>
      )}
    </div>
  )
}
