import { useEffect, useState } from 'react'

import { Badge } from '@/components/ui'
import type { AttemptResult, StudyItem } from '@/lib/types'

/** Anki's four buttons, mapped straight onto FSRS ratings. */
const RATINGS = [
  { value: 1, label: 'Again', hint: 'No idea', tone: 'var(--danger)' },
  { value: 2, label: 'Hard', hint: 'Barely', tone: 'var(--warning)' },
  { value: 3, label: 'Good', hint: 'Got it', tone: 'var(--info)' },
  { value: 4, label: 'Easy', hint: 'Instant', tone: 'var(--success)' },
] as const

export function Flashcards({
  item,
  result,
  onRate,
  onNext,
  submitting,
}: {
  item: StudyItem
  result: AttemptResult | null
  onRate: (rating: number) => void
  onNext: () => void
  submitting: boolean
}) {
  const [revealed, setRevealed] = useState(false)
  const [showHint, setShowHint] = useState(false)

  useEffect(() => {
    setRevealed(false)
    setShowHint(false)
  }, [item.id])

  // Space reveals, then 1-4 rates. Keeps a long session on the keyboard.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLInputElement) return
      if (!revealed && (event.code === 'Space' || event.code === 'Enter')) {
        event.preventDefault()
        setRevealed(true)
        return
      }
      if (revealed && !result && ['1', '2', '3', '4'].includes(event.key)) {
        event.preventDefault()
        onRate(Number(event.key))
      }
      if (result && (event.code === 'Space' || event.code === 'Enter')) {
        event.preventDefault()
        onNext()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [revealed, result, onRate, onNext])

  const back = typeof result?.correct_answer === 'string' ? result.correct_answer : null

  return (
    <div className="space-y-4">
      <div className="card min-h-56 p-6">
        <div className="mb-3 flex items-center justify-between gap-2">
          <Badge>{item.concept_name}</Badge>
          {item.payload.hint && !revealed && (
            <button
              type="button"
              className="btn px-2 py-0.5 text-xs"
              onClick={() => setShowHint(true)}
            >
              Hint
            </button>
          )}
        </div>

        <p className="text-lg leading-relaxed">{item.payload.front}</p>

        {showHint && item.payload.hint && !revealed && (
          <p className="mt-3 text-sm italic text-muted">{item.payload.hint}</p>
        )}

        {revealed && (
          <div className="mt-5 border-t pt-4" style={{ borderColor: 'var(--border)' }}>
            <p className="text-xs uppercase tracking-wide text-subtle">Answer</p>
            <p className="mt-1 leading-relaxed">{back ?? '…'}</p>
          </div>
        )}
      </div>

      {!revealed ? (
        <button type="button" className="btn btn-primary w-full" onClick={() => setRevealed(true)}>
          Show answer <span className="text-xs opacity-70">space</span>
        </button>
      ) : result ? (
        <button type="button" className="btn btn-primary w-full" onClick={onNext}>
          Next <span className="text-xs opacity-70">space</span>
        </button>
      ) : (
        <div>
          <p className="mb-2 text-center text-xs text-subtle">How well did you know it?</p>
          <div className="grid grid-cols-4 gap-2">
            {RATINGS.map((rating) => (
              <button
                key={rating.value}
                type="button"
                className="btn flex-col py-2"
                style={{ borderColor: rating.tone, color: rating.tone }}
                disabled={submitting}
                onClick={() => onRate(rating.value)}
              >
                <span className="font-medium">{rating.label}</span>
                <span className="text-[10px] opacity-70">{rating.hint}</span>
                <span className="text-[10px] opacity-50">{rating.value}</span>
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
