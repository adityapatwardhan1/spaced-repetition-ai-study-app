import type { AttemptResult, MatchPair, StudyItem } from '@/lib/types'

export function flashcardItem(overrides: Partial<StudyItem> = {}): StudyItem {
  return {
    id: 'item-flash-1',
    kind: 'flashcard',
    concept_id: 'concept-1',
    concept_name: 'Bayes theorem',
    difficulty: 0.4,
    payload: {
      front: 'What does Bayes theorem relate?',
      hint: 'prior and likelihood',
    },
    index: 0,
    total: 5,
    ...overrides,
  }
}

export function mcqItem(overrides: Partial<StudyItem> = {}): StudyItem {
  return {
    id: 'item-mcq-1',
    kind: 'mcq',
    concept_id: 'concept-1',
    concept_name: 'Entropy',
    difficulty: 0.5,
    payload: {
      question: 'Entropy measures what?',
      options: ['Uncertainty', 'Velocity', 'Mass', 'Charge'],
    },
    index: 1,
    total: 5,
    ...overrides,
  }
}

export function fillBlankItem(overrides: Partial<StudyItem> = {}): StudyItem {
  return {
    id: 'item-blank-1',
    kind: 'fill_blank',
    concept_id: 'concept-2',
    concept_name: 'Gradient descent',
    difficulty: 0.3,
    payload: {
      prompt: 'Gradient descent follows the _____ of the loss.',
    },
    index: 2,
    total: 5,
    ...overrides,
  }
}

export function conceptualItem(overrides: Partial<StudyItem> = {}): StudyItem {
  return {
    id: 'item-concept-1',
    kind: 'conceptual',
    concept_id: 'concept-3',
    concept_name: 'Overfitting',
    difficulty: 0.6,
    payload: {
      question: 'Explain overfitting in one paragraph.',
    },
    index: 3,
    total: 5,
    ...overrides,
  }
}

export function matchPairs(): MatchPair[] {
  return [
    {
      item_id: 'pair-1',
      term: 'Precision',
      definition: 'Fraction of predicted positives that are true',
      concept_id: 'c-1',
    },
    {
      item_id: 'pair-2',
      term: 'Recall',
      definition: 'Fraction of actual positives that are found',
      concept_id: 'c-2',
    },
    {
      item_id: 'pair-3',
      term: 'F1 score',
      definition: 'Harmonic mean of precision and recall',
      concept_id: 'c-3',
    },
  ]
}

export function attemptResult(overrides: Partial<AttemptResult> = {}): AttemptResult {
  return {
    attempt_id: 'attempt-1',
    item_id: 'item-1',
    concept_id: 'concept-1',
    concept_name: 'Bayes theorem',
    score: 1,
    is_correct: true,
    grader: 'exact',
    correct_answer: 'priors and likelihoods',
    explanation: null,
    rationale: null,
    missing_points: [],
    incorrect_claims: [],
    fsrs_rating: 3,
    mastery_level: 4,
    previous_mastery: 3,
    due_at: null,
    interval_days: 2,
    should_repeat: false,
    ...overrides,
  }
}
