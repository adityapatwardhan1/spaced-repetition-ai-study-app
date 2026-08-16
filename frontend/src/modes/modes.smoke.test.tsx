import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { Flashcards } from '@/modes/Flashcards'
import { Match } from '@/modes/Match'
import { Question } from '@/modes/Question'
import {
  attemptResult,
  conceptualItem,
  fillBlankItem,
  flashcardItem,
  matchPairs,
  mcqItem,
} from '@/test/fixtures'

describe('Flashcards mode smoke', () => {
  it('shows the front, reveals the back, and accepts a rating', () => {
    const onRate = vi.fn()
    const onNext = vi.fn()
    const item = flashcardItem()

    const { rerender } = render(
      <Flashcards
        item={item}
        result={null}
        onRate={onRate}
        onNext={onNext}
        submitting={false}
      />,
    )

    expect(screen.getByText(item.payload.front!)).toBeInTheDocument()
    expect(screen.getByText(item.concept_name)).toBeInTheDocument()
    expect(screen.queryByText('Again')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /show answer/i }))
    expect(screen.getByText('Again')).toBeInTheDocument()
    expect(screen.getByText('Easy')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /good/i }))
    expect(onRate).toHaveBeenCalledWith(3)

    const result = attemptResult({
      item_id: item.id,
      correct_answer: 'It relates prior and likelihood.',
    })
    rerender(
      <Flashcards
        item={item}
        result={result}
        onRate={onRate}
        onNext={onNext}
        submitting={false}
      />,
    )
    expect(screen.getByText('It relates prior and likelihood.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /next/i }))
    expect(onNext).toHaveBeenCalled()
  })
})

describe('Quiz / learn question smoke', () => {
  it('lets the learner pick an MCQ option and submit', () => {
    const onSubmit = vi.fn()
    const item = mcqItem()

    render(
      <Question
        item={item}
        result={null}
        onSubmit={onSubmit}
        onNext={vi.fn()}
        onOverride={vi.fn()}
        submitting={false}
        isLast={false}
      />,
    )

    expect(screen.getByText(item.payload.question!)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /uncertainty/i }))
    fireEvent.click(screen.getByRole('button', { name: /^submit$/i }))
    expect(onSubmit).toHaveBeenCalledWith({ selected_index: 0 })
  })

  it('accepts a fill-in-the-blank answer', () => {
    const onSubmit = vi.fn()
    const item = fillBlankItem()

    render(
      <Question
        item={item}
        result={null}
        onSubmit={onSubmit}
        onNext={vi.fn()}
        onOverride={vi.fn()}
        submitting={false}
        isLast={false}
      />,
    )

    const input = screen.getByPlaceholderText(/fill in the blank/i)
    fireEvent.change(input, { target: { value: 'negative gradient' } })
    fireEvent.click(screen.getByRole('button', { name: /^submit$/i }))
    expect(onSubmit).toHaveBeenCalledWith({ response_text: 'negative gradient' })
  })

  it('accepts a conceptual short answer and shows feedback after grading', () => {
    const onSubmit = vi.fn()
    const onNext = vi.fn()
    const item = conceptualItem()

    const { rerender } = render(
      <Question
        item={item}
        result={null}
        onSubmit={onSubmit}
        onNext={onNext}
        onOverride={vi.fn()}
        submitting={false}
        isLast={true}
      />,
    )

    const area = screen.getByPlaceholderText(/explain in a few sentences/i)
    fireEvent.change(area, {
      target: { value: 'The model fits training noise and fails to generalize.' },
    })
    fireEvent.click(screen.getByRole('button', { name: /^submit$/i }))
    expect(onSubmit).toHaveBeenCalled()

    const result = attemptResult({
      item_id: item.id,
      concept_name: item.concept_name,
      grader: 'llm',
      score: 0.85,
      rationale: 'Covered the key idea of generalization failure.',
      missing_points: [],
    })
    rerender(
      <Question
        item={item}
        result={result}
        onSubmit={onSubmit}
        onNext={onNext}
        onOverride={vi.fn()}
        submitting={false}
        isLast={true}
      />,
    )

    expect(screen.getByText('Correct')).toBeInTheDocument()
    expect(screen.getByText(/covered the key idea/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /see results/i }))
    expect(onNext).toHaveBeenCalled()
  })
})

describe('Match mode smoke', () => {
  it('matches a correct pair and finishes the board', () => {
    const onPair = vi.fn()
    const onDone = vi.fn()
    const pairs = matchPairs()

    render(
      <Match pairs={pairs} onPair={onPair} onDone={onDone} submitting={false} />,
    )

    expect(screen.getByText(/3 left/i)).toBeInTheDocument()
    expect(screen.getByText('Terms')).toBeInTheDocument()
    expect(screen.getByText('Definitions')).toBeInTheDocument()

    for (const pair of pairs) {
      fireEvent.click(screen.getByRole('button', { name: pair.term }))
      fireEvent.click(screen.getByRole('button', { name: pair.definition }))
    }

    expect(onPair).toHaveBeenCalledTimes(3)
    expect(screen.getByText(/all matched/i)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /see results/i }))
    expect(onDone).toHaveBeenCalled()
  })

  it('does not mark a mismatched pair as done', () => {
    const onPair = vi.fn()
    const pairs = matchPairs()

    render(
      <Match pairs={pairs} onPair={onPair} onDone={vi.fn()} submitting={false} />,
    )

    fireEvent.click(screen.getByRole('button', { name: pairs[0].term }))
    fireEvent.click(screen.getByRole('button', { name: pairs[1].definition }))

    expect(onPair).toHaveBeenCalledWith(pairs[0].item_id, pairs[1].definition)
    expect(screen.getByText(/3 left/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /see results/i })).not.toBeInTheDocument()
  })
})
