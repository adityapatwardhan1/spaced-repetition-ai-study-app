/** Mastery band labels, so a number always comes with a plain-language meaning. */
export function masteryLabel(level: number): string {
  if (level <= 2) return 'New'
  if (level <= 4) return 'Learning'
  if (level <= 6) return 'Familiar'
  if (level <= 8) return 'Strong'
  return 'Mastered'
}

export function masteryColor(level: number): string {
  if (level <= 2) return 'var(--danger)'
  if (level <= 4) return 'var(--warning)'
  if (level <= 6) return 'var(--info)'
  if (level <= 8) return 'var(--accent)'
  return 'var(--success)'
}

export function relativeTime(iso: string | null | undefined): string {
  if (!iso) return 'never'
  const then = new Date(iso).getTime()
  const diff = then - Date.now()
  const abs = Math.abs(diff)

  const minute = 60_000
  const hour = 60 * minute
  const day = 24 * hour

  let value: number
  let unit: string
  if (abs < hour) {
    value = Math.round(abs / minute)
    unit = 'min'
  } else if (abs < day) {
    value = Math.round(abs / hour)
    unit = 'hour'
  } else if (abs < 60 * day) {
    value = Math.round(abs / day)
    unit = 'day'
  } else {
    value = Math.round(abs / (30 * day))
    unit = 'month'
  }

  const plural = value === 1 ? '' : 's'
  if (abs < minute) return 'just now'
  return diff < 0 ? `${value} ${unit}${plural} ago` : `in ${value} ${unit}${plural}`
}

export function formatInterval(days: number | null | undefined): string {
  if (days == null) return ''
  if (days < 1 / 24) return `${Math.max(1, Math.round(days * 24 * 60))} min`
  if (days < 1) return `${Math.round(days * 24)} hours`
  if (days < 30) return `${Math.round(days)} days`
  if (days < 365) return `${Math.round(days / 30)} months`
  return `${(days / 365).toFixed(1)} years`
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export function formatPercent(value: number): string {
  return `${Math.round(value * 100)}%`
}

export function formatDuration(seconds: number | null): string {
  if (seconds == null) return ''
  if (seconds < 60) return `${Math.round(seconds)}s`
  const minutes = Math.floor(seconds / 60)
  const rest = Math.round(seconds % 60)
  return `${minutes}m ${rest}s`
}

export const MODE_LABELS: Record<string, string> = {
  flashcards: 'Flashcards',
  quiz: 'Quiz',
  match: 'Matching',
  learn: 'Learn',
}

export const ITEM_KIND_LABELS: Record<string, string> = {
  flashcard: 'Flashcard',
  mcq: 'Multiple choice',
  fill_blank: 'Fill in the blank',
  conceptual: 'Short answer',
  match_pair: 'Match pair',
}

export const STATUS_LABELS: Record<string, string> = {
  pending: 'Queued',
  parsing: 'Reading document',
  embedding: 'Building index',
  extracting: 'Finding concepts',
  ready: 'Ready',
  failed: 'Failed',
}
