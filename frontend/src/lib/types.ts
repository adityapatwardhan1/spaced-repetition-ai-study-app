export type SourceKind = 'source' | 'notes'
export type SourceStatus =
  | 'pending'
  | 'parsing'
  | 'embedding'
  | 'extracting'
  | 'ready'
  | 'failed'
export type ItemKind = 'flashcard' | 'mcq' | 'fill_blank' | 'conceptual' | 'match_pair'
export type SessionMode = 'flashcards' | 'quiz' | 'match' | 'learn'
export type BankMode = 'bank' | 'mixed' | 'fresh'
export type Grader = 'exact' | 'fuzzy' | 'llm' | 'self_rated' | 'override'

export interface StudySet {
  id: string
  name: string
  description: string | null
  archived_at: string | null
  created_at: string
  source_count: number
  concept_count: number
  due_count: number
}

export interface Source {
  id: string
  study_set_id: string
  kind: SourceKind
  original_filename: string
  mime_type: string
  byte_size: number
  status: SourceStatus
  error_message: string | null
  warnings: string[]
  page_count: number | null
  char_count: number
  created_at: string
  chunk_count: number
}

export interface StudySetDetail extends StudySet {
  sources: Source[]
}

export interface Concept {
  id: string
  study_set_id: string
  name: string
  aliases: string[]
  summary: string | null
  kind: string
  salience: number
  is_active: boolean
  mastery_level: number
  last_tested_at: string | null
  due_at: string | null
  retrievability: number | null
  is_due: boolean
  reps: number
  lapses: number
  total_attempts: number
  recent_accuracy: number
  item_count: number
}

export interface Job {
  id: string
  kind: string
  status: 'pending' | 'running' | 'succeeded' | 'failed'
  attempts: number
  max_attempts: number
  progress: number
  progress_total: number
  progress_message: string | null
  last_error: string | null
  prompt_tokens: number
  completion_tokens: number
  created_at: string
  finished_at: string | null
}

export interface StudySession {
  id: string
  study_set_id: string
  mode: SessionMode
  config: Record<string, unknown>
  started_at: string | null
  ended_at: string | null
  score: number | null
  concept_ids: string[]
  total_items: number
  cursor: number
}

export interface StudyItem {
  id: string
  kind: ItemKind
  concept_id: string
  concept_name: string
  difficulty: number
  payload: {
    front?: string
    hint?: string | null
    question?: string
    options?: string[]
    prompt?: string
    term?: string
  }
  index: number
  total: number
}

export interface MatchPair {
  item_id: string
  term: string
  definition: string
  concept_id: string
}

export interface MatchBoard {
  session_id: string
  pairs: MatchPair[]
}

export interface AttemptResult {
  attempt_id: string
  item_id: string
  concept_id: string
  concept_name: string
  score: number
  is_correct: boolean
  grader: Grader
  correct_answer: unknown
  explanation: string | null
  rationale: string | null
  missing_points: string[]
  incorrect_claims: string[]
  fsrs_rating: number
  mastery_level: number
  previous_mastery: number
  due_at: string | null
  interval_days: number | null
  should_repeat: boolean
}

export interface ConceptResult {
  concept_id: string
  concept_name: string
  asked: number
  correct: number
  average_score: number
  mastery_level: number
  mastery_delta: number
}

export interface SessionSummary {
  session_id: string
  mode: SessionMode
  total_items: number
  answered: number
  correct: number
  score: number
  duration_seconds: number | null
  concept_results: ConceptResult[]
}

export interface StudySetStats {
  study_set_id: string
  concept_count: number
  active_concept_count: number
  due_now: number
  never_tested: number
  average_mastery: number
  mastery_histogram: { level: number; count: number }[]
  due_forecast: { date: string; count: number }[]
  weakest_concepts: Concept[]
  total_attempts: number
  overall_accuracy: number
}

export interface Readiness {
  concept_count: number
  item_counts: Partial<Record<ItemKind, number>>
  can_study: boolean
}
