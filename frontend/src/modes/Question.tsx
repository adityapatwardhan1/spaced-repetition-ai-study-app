import { useEffect, useRef, useState } from 'react'

import { Badge } from '@/components/ui'
import { ITEM_KIND_LABELS } from '@/lib/format'
import type { AttemptResult, StudyItem } from '@/lib/types'

import { Feedback } from './Feedback'

/** Handles the three answered-by-typing-or-choosing question kinds: multiple
 *  choice, fill in the blank, and short answer. They differ only in how the
 *  response is captured and how it gets graded. */
export function Question({
  item,
  result,
  onSubmit,
  onNext,
  onOverride,
  submitting,
  isLast,
}: {
  item: StudyItem
  result: AttemptResult | null
  onSubmit: (payload: { response_text?: string; selected_index?: number }) => void
  onNext: () => void
  onOverride: (isCorrect: boolean) => void
  submitting: boolean
  isLast: boolean
}) {
  const [text, setText] = useState('')
  const [choice, setChoice] = useState<number | null>(null)
  const inputRef = useRef<HTMLInputElement | HTMLTextAreaElement | null>(null)

  useEffect(() => {
    setText('')
    setChoice(null)
    inputRef.current?.focus()
  }, [item.id])

  const canSubmit = item.kind === 'mcq' ? choice !== null : text.trim().length > 0

  const submit = () => {
    if (!canSubmit || submitting || result) return
    if (item.kind === 'mcq') onSubmit({ selected_index: choice ?? undefined })
    else onSubmit({ response_text: text })
  }

  const prompt =
    item.kind === 'mcq'
      ? item.payload.question
      : item.kind === 'fill_blank'
        ? item.payload.prompt
        : item.payload.question

  return (
    <div className="space-y-4">
      <div className="card p-5">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <Badge>{item.concept_name}</Badge>
          <Badge tone="info">{ITEM_KIND_LABELS[item.kind]}</Badge>
        </div>

        <p className="text-base leading-relaxed whitespace-pre-wrap">{prompt}</p>

        {item.kind === 'mcq' && (
          <ul className="mt-4 space-y-2">
            {(item.payload.options ?? []).map((option, index) => {
              const isChosen = choice === index
              const isAnswer = result && result.correct_answer === index
              const isWrongChoice = result && isChosen && !result.is_correct

              let borderColor = 'var(--border)'
              if (isAnswer) borderColor = 'var(--success)'
              else if (isWrongChoice) borderColor = 'var(--danger)'
              else if (isChosen) borderColor = 'var(--accent)'

              return (
                <li key={option}>
                  <button
                    type="button"
                    disabled={!!result || submitting}
                    onClick={() => setChoice(index)}
                    className="flex w-full items-start gap-3 rounded-lg border p-3 text-left text-sm transition disabled:cursor-default"
                    style={{
                      borderColor,
                      background: isChosen || isAnswer ? 'var(--bg-inset)' : 'transparent',
                    }}
                  >
                    <span
                      aria-hidden
                      className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full border text-xs"
                      style={{ borderColor }}
                    >
                      {String.fromCharCode(65 + index)}
                    </span>
                    <span>{option}</span>
                  </button>
                </li>
              )
            })}
          </ul>
        )}

        {item.kind === 'fill_blank' && (
          <input
            ref={inputRef as React.Ref<HTMLInputElement>}
            className="input mt-4"
            placeholder="Fill in the blank"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault()
                if (result) onNext()
                else submit()
              }
            }}
            disabled={!!result}
            autoFocus
          />
        )}

        {item.kind === 'conceptual' && (
          <>
            <textarea
              ref={inputRef as React.Ref<HTMLTextAreaElement>}
              className="input mt-4"
              rows={5}
              placeholder="Explain in a few sentences."
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
                  e.preventDefault()
                  submit()
                }
              }}
              disabled={!!result}
              autoFocus
            />
            {!result && (
              <p className="mt-1 text-xs text-subtle">
                Graded against the key points in your own material, not outside knowledge.
                Press Cmd/Ctrl + Enter to submit.
              </p>
            )}
          </>
        )}
      </div>

      {result ? (
        <>
          <Feedback result={result} onOverride={onOverride} />
          <button type="button" className="btn btn-primary w-full" onClick={onNext}>
            {isLast ? 'See results' : 'Next question'}
          </button>
        </>
      ) : (
        <button
          type="button"
          className="btn btn-primary w-full"
          disabled={!canSubmit || submitting}
          onClick={submit}
        >
          {submitting
            ? item.kind === 'conceptual'
              ? 'Grading your answer…'
              : 'Checking…'
            : 'Submit'}
        </button>
      )}
    </div>
  )
}
