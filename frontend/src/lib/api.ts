import type {
  AttemptResult,
  Concept,
  Job,
  MatchBoard,
  Readiness,
  SessionMode,
  SessionSummary,
  Source,
  StudyItem,
  StudySession,
  StudySet,
  StudySetDetail,
  StudySetStats,
} from './types'

const BASE = '/api'

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...init?.headers,
    },
  })

  if (!response.ok) {
    // FastAPI puts the useful message in `detail`; surface it rather than a bare status.
    let detail = `${response.status} ${response.statusText}`
    try {
      const body = await response.json()
      if (typeof body?.detail === 'string') detail = body.detail
      else if (Array.isArray(body?.detail)) {
        detail = body.detail.map((d: { msg?: string }) => d.msg ?? '').join('; ')
      }
    } catch {
      // response had no JSON body
    }
    throw new ApiError(detail, response.status)
  }

  if (response.status === 204) return undefined as T
  const text = await response.text()
  return (text ? JSON.parse(text) : null) as T
}

export const api = {
  // ---------------------------------------------------------- study sets
  listStudySets: () => request<StudySet[]>('/study-sets'),

  getStudySet: (id: string) => request<StudySetDetail>(`/study-sets/${id}`),

  createStudySet: (body: { name: string; description?: string }) =>
    request<StudySet>('/study-sets', { method: 'POST', body: JSON.stringify(body) }),

  updateStudySet: (id: string, body: { name?: string; description?: string; archived?: boolean }) =>
    request<StudySet>(`/study-sets/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),

  deleteStudySet: (id: string) => request<void>(`/study-sets/${id}`, { method: 'DELETE' }),

  // -------------------------------------------------------------- sources
  uploadSource: (studySetId: string, file: File, kind: 'source' | 'notes') => {
    const form = new FormData()
    form.append('file', file)
    form.append('kind', kind)
    return request<{ source: Source; job_id: string | null; duplicate: boolean }>(
      `/study-sets/${studySetId}/sources`,
      { method: 'POST', body: form },
    )
  },

  createTextSource: (
    studySetId: string,
    body: { title: string; text: string; kind: 'source' | 'notes' },
  ) =>
    request<{ source: Source; job_id: string | null; duplicate: boolean }>(
      `/study-sets/${studySetId}/sources/text`,
      { method: 'POST', body: JSON.stringify(body) },
    ),

  deleteSource: (id: string) => request<void>(`/sources/${id}`, { method: 'DELETE' }),

  reingestSource: (id: string) =>
    request<{ source: Source; job_id: string | null }>(`/sources/${id}/reingest`, {
      method: 'POST',
    }),

  listJobs: (studySetId: string) => request<Job[]>(`/study-sets/${studySetId}/jobs`),

  getJob: (id: string) => request<Job>(`/jobs/${id}`),

  // ------------------------------------------------------------- concepts
  listConcepts: (studySetId: string, sort = 'mastery', includeInactive = false) =>
    request<Concept[]>(
      `/study-sets/${studySetId}/concepts?sort=${sort}&include_inactive=${includeInactive}`,
    ),

  updateConcept: (
    id: string,
    body: { name?: string; summary?: string; is_active?: boolean; kind?: string },
  ) => request<Concept>(`/concepts/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),

  mergeConcepts: (keepId: string, mergeId: string) =>
    request<Concept>('/concepts/merge', {
      method: 'POST',
      body: JSON.stringify({ keep_id: keepId, merge_id: mergeId }),
    }),

  generateItems: (conceptId: string, count = 4) =>
    request<{ job_id: string }>(`/concepts/${conceptId}/generate?count=${count}`, {
      method: 'POST',
    }),

  stats: (studySetId: string) => request<StudySetStats>(`/study-sets/${studySetId}/stats`),

  readiness: (studySetId: string) => request<Readiness>(`/study-sets/${studySetId}/readiness`),

  // ------------------------------------------------------------- sessions
  startSession: (
    studySetId: string,
    body: {
      mode: SessionMode
      size?: number
      concept_ids?: string[]
      include_notes?: boolean
      composition?: Record<string, number>
      bank_mode?: import('@/lib/types').BankMode
      regenerate?: boolean
    },
  ) =>
    request<StudySession>(`/study-sets/${studySetId}/sessions`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  getSession: (id: string) => request<StudySession>(`/sessions/${id}`),

  nextItem: (sessionId: string) => request<StudyItem | null>(`/sessions/${sessionId}/next`),

  matchBoard: (sessionId: string) => request<MatchBoard>(`/sessions/${sessionId}/board`),

  submitAttempt: (
    sessionId: string,
    body: {
      item_id: string
      response_text?: string
      selected_index?: number
      self_rating?: number
      latency_ms?: number
    },
  ) =>
    request<AttemptResult>(`/sessions/${sessionId}/attempts`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  overrideGrade: (sessionId: string, attemptId: string, isCorrect: boolean) =>
    request<AttemptResult>(`/sessions/${sessionId}/override`, {
      method: 'POST',
      body: JSON.stringify({ attempt_id: attemptId, is_correct: isCorrect }),
    }),

  finishSession: (sessionId: string) =>
    request<SessionSummary>(`/sessions/${sessionId}/finish`, { method: 'POST' }),

  sessionSummary: (sessionId: string) =>
    request<SessionSummary>(`/sessions/${sessionId}/summary`),

  health: () => request<{ status: string; openrouter_key_configured: boolean }>('/health'),
}
