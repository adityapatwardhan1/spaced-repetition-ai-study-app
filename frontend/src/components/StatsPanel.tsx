import { useQuery } from '@tanstack/react-query'

import { api } from '@/lib/api'
import { formatPercent, masteryColor } from '@/lib/format'

import { Loading, MasteryBar } from './ui'

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="card p-3">
      <p className="text-xs uppercase tracking-wide text-subtle">{label}</p>
      <p className="mt-1 text-xl font-semibold">{value}</p>
      {hint && <p className="text-xs text-subtle">{hint}</p>}
    </div>
  )
}

export function StatsPanel({ studySetId }: { studySetId: string }) {
  const { data, isLoading } = useQuery({
    queryKey: ['stats', studySetId],
    queryFn: () => api.stats(studySetId),
  })

  if (isLoading) return <Loading label="Loading stats" />
  if (!data) return null

  const maxBucket = Math.max(1, ...data.mastery_histogram.map((b) => b.count))
  const maxForecast = Math.max(1, ...data.due_forecast.map((d) => d.count))

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Due now" value={String(data.due_now)} hint="ready to review" />
        <Stat
          label="Average mastery"
          value={data.average_mastery ? data.average_mastery.toFixed(1) : '—'}
          hint="out of 10"
        />
        <Stat label="Not yet tested" value={String(data.never_tested)} hint="new concepts" />
        <Stat
          label="Accuracy"
          value={data.total_attempts ? formatPercent(data.overall_accuracy) : '—'}
          hint={`${data.total_attempts} answers`}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="card p-4">
          <h3 className="mb-3 text-sm font-medium">Mastery distribution</h3>
          {data.active_concept_count === 0 ? (
            <p className="text-xs text-subtle">No concepts yet.</p>
          ) : (
            <div className="flex h-32 items-end gap-1">
              {data.mastery_histogram.map((bucket) => (
                <div key={bucket.level} className="flex flex-1 flex-col items-center gap-1">
                  <div className="flex w-full flex-1 items-end">
                    <div
                      className="w-full rounded-t transition-all"
                      style={{
                        height: `${(bucket.count / maxBucket) * 100}%`,
                        minHeight: bucket.count > 0 ? '3px' : '0',
                        background: masteryColor(bucket.level),
                      }}
                      title={`Level ${bucket.level}: ${bucket.count} concept${
                        bucket.count === 1 ? '' : 's'
                      }`}
                    />
                  </div>
                  <span className="text-[10px] text-subtle">{bucket.level}</span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card p-4">
          <h3 className="mb-3 text-sm font-medium">Review forecast</h3>
          <div className="flex h-32 items-end gap-0.5">
            {data.due_forecast.map((day, index) => (
              <div key={day.date} className="flex flex-1 flex-col items-center gap-1">
                <div className="flex w-full flex-1 items-end">
                  <div
                    className="w-full rounded-t"
                    style={{
                      height: `${(day.count / maxForecast) * 100}%`,
                      minHeight: day.count > 0 ? '3px' : '0',
                      background: index === 0 ? 'var(--accent)' : 'var(--accent-muted)',
                    }}
                    title={`${day.date}: ${day.count} due`}
                  />
                </div>
                {index % 7 === 0 && (
                  <span className="text-[10px] text-subtle">
                    {index === 0 ? 'today' : `+${index}d`}
                  </span>
                )}
              </div>
            ))}
          </div>
          <p className="mt-2 text-xs text-subtle">
            Concepts you know well stretch further out and stop appearing here.
          </p>
        </div>
      </div>

      {data.weakest_concepts.length > 0 && (
        <div className="card p-4">
          <h3 className="mb-3 text-sm font-medium">Needs the most work</h3>
          <ul className="space-y-2">
            {data.weakest_concepts.map((concept) => (
              <li key={concept.id} className="flex items-center justify-between gap-3">
                <span className="truncate text-sm">{concept.name}</span>
                <MasteryBar level={concept.mastery_level} />
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
