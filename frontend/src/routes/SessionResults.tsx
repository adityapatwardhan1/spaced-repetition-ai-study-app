import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'

import { MasteryBar } from '@/components/ui'
import { ErrorNote, Loading } from '@/components/ui'
import { api } from '@/lib/api'
import { MODE_LABELS, formatDuration, formatPercent } from '@/lib/format'

function encouragement(score: number, answered: number): string {
  if (answered === 0) return 'Nothing was answered in this session.'
  if (score >= 0.9) return 'Excellent. These concepts will not resurface for a while.'
  if (score >= 0.7) return 'Solid work. The weaker concepts are already scheduled to come back sooner.'
  if (score >= 0.4) return 'Worth another pass. The concepts you missed will return soon.'
  return 'This material is still new. It will come back quickly until it sticks.'
}

export function SessionResults() {
  const { id = '' } = useParams()

  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['session-summary', id],
    queryFn: () => api.sessionSummary(id),
  })

  const session = useQuery({
    queryKey: ['session', id],
    queryFn: () => api.getSession(id),
  })

  if (isLoading) return <Loading label="Tallying results" />
  if (error) return <ErrorNote error={error} onRetry={refetch} />
  if (!data) return null

  const accuracy = data.answered > 0 ? data.correct / data.answered : 0

  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <div className="text-center">
        <p className="text-xs uppercase tracking-wide text-subtle">
          {MODE_LABELS[data.mode]} complete
        </p>
        <p className="mt-2 text-4xl font-semibold" style={{ color: 'var(--accent)' }}>
          {formatPercent(accuracy)}
        </p>
        <p className="mt-1 text-sm text-muted">
          {data.correct} of {data.answered} correct
          {data.duration_seconds != null && ` · ${formatDuration(data.duration_seconds)}`}
        </p>
        <p className="mx-auto mt-3 max-w-md text-sm text-muted">
          {encouragement(data.score, data.answered)}
        </p>
      </div>

      {data.concept_results.length > 0 && (
        <div className="card p-4">
          <h2 className="mb-3 text-sm font-medium">By concept</h2>
          <ul className="space-y-2.5">
            {data.concept_results.map((concept) => (
              <li key={concept.concept_id} className="flex flex-wrap items-center gap-3">
                <span className="min-w-0 flex-1 truncate text-sm">{concept.concept_name}</span>
                <span className="text-xs text-muted">
                  {concept.correct}/{concept.asked}
                </span>
                <MasteryBar level={concept.mastery_level} />
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-subtle">
            Weakest concepts are listed first. Their next review is already scheduled.
          </p>
        </div>
      )}

      <div className="flex gap-2">
        <Link
          to={session.data ? `/sets/${session.data.study_set_id}` : '/'}
          className="btn btn-primary flex-1"
        >
          Back to study set
        </Link>
      </div>
    </div>
  )
}
