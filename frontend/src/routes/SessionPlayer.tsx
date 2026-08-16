import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { ErrorNote, Loading, ProgressBar } from '@/components/ui'
import { api } from '@/lib/api'
import { MODE_LABELS } from '@/lib/format'
import { Flashcards } from '@/modes/Flashcards'
import { Match } from '@/modes/Match'
import { Question } from '@/modes/Question'
import type { AttemptResult } from '@/lib/types'

export function SessionPlayer() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [result, setResult] = useState<AttemptResult | null>(null)
  const shownAt = useRef<number>(Date.now())

  const session = useQuery({
    queryKey: ['session', id],
    queryFn: () => api.getSession(id),
  })

  const mode = session.data?.mode

  const item = useQuery({
    queryKey: ['session-item', id, session.data?.cursor],
    queryFn: () => api.nextItem(id),
    enabled: !!session.data && mode !== 'match',
  })

  const board = useQuery({
    queryKey: ['session-board', id],
    queryFn: () => api.matchBoard(id),
    enabled: mode === 'match',
  })

  const submit = useMutation({
    mutationFn: (body: {
      item_id: string
      response_text?: string
      selected_index?: number
      self_rating?: number
    }) =>
      api.submitAttempt(id, {
        ...body,
        latency_ms: Date.now() - shownAt.current,
      }),
    onSuccess: (data) => setResult(data),
  })

  const override = useMutation({
    mutationFn: ({ attemptId, isCorrect }: { attemptId: string; isCorrect: boolean }) =>
      api.overrideGrade(id, attemptId, isCorrect),
    onSuccess: (data) => setResult(data),
  })

  const finish = useMutation({
    mutationFn: () => api.finishSession(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['concepts'] })
      queryClient.invalidateQueries({ queryKey: ['stats'] })
      queryClient.invalidateQueries({ queryKey: ['study-sets'] })
      navigate(`/sessions/${id}/results`)
    },
  })

  const advance = useCallback(async () => {
    setResult(null)
    shownAt.current = Date.now()
    const fresh = await queryClient.fetchQuery({
      queryKey: ['session', id],
      queryFn: () => api.getSession(id),
    })
    if (fresh.cursor >= fresh.total_items) {
      finish.mutate()
    } else {
      await queryClient.invalidateQueries({ queryKey: ['session-item', id] })
    }
  }, [id, queryClient, finish])

  if (session.isLoading) return <Loading label="Loading session" />
  if (session.error) return <ErrorNote error={session.error} onRetry={session.refetch} />
  if (!session.data) return null

  const data = session.data
  const answered = data.cursor
  const total = data.total_items

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <div className="flex items-center justify-between gap-4">
        <div>
          <Link to={`/sets/${data.study_set_id}`} className="text-xs text-muted hover:underline">
            ← Leave session
          </Link>
          <h1 className="mt-1 text-lg">{MODE_LABELS[data.mode]}</h1>
        </div>
        <button
          type="button"
          className="btn text-xs"
          onClick={() => finish.mutate()}
          disabled={finish.isPending}
        >
          Finish early
        </button>
      </div>

      {mode !== 'match' && <ProgressBar value={answered} total={total} label="Progress" />}

      {submit.isError && <ErrorNote error={submit.error} />}
      {finish.isError && <ErrorNote error={finish.error} />}

      {mode === 'match' ? (
        board.isLoading ? (
          <Loading label="Dealing the board" />
        ) : board.error ? (
          <ErrorNote error={board.error} onRetry={board.refetch} />
        ) : board.data ? (
          <Match
            pairs={board.data.pairs}
            submitting={finish.isPending}
            onPair={(itemId, definition) =>
              submit.mutate({ item_id: itemId, response_text: definition })
            }
            onDone={() => finish.mutate()}
          />
        ) : null
      ) : item.isLoading ? (
        <Loading label="Loading question" />
      ) : item.error ? (
        <ErrorNote error={item.error} onRetry={item.refetch} />
      ) : !item.data ? (
        <div className="card p-6 text-center">
          <p className="text-sm text-muted">Nothing left in this session.</p>
          <button
            type="button"
            className="btn btn-primary mt-3"
            onClick={() => finish.mutate()}
          >
            See results
          </button>
        </div>
      ) : item.data.kind === 'flashcard' ? (
        <Flashcards
          item={item.data}
          result={result}
          submitting={submit.isPending}
          onRate={(rating) =>
            submit.mutate({ item_id: item.data!.id, self_rating: rating })
          }
          onNext={advance}
        />
      ) : (
        <Question
          item={item.data}
          result={result}
          submitting={submit.isPending}
          isLast={answered + 1 >= total}
          onSubmit={(payload) => submit.mutate({ item_id: item.data!.id, ...payload })}
          onNext={advance}
          onOverride={(isCorrect) => {
            if (result) override.mutate({ attemptId: result.attempt_id, isCorrect })
          }}
        />
      )}

      {result?.should_repeat && (
        <p className="text-center text-xs" style={{ color: 'var(--warning)' }}>
          This one comes back later in the session.
        </p>
      )}
    </div>
  )
}
