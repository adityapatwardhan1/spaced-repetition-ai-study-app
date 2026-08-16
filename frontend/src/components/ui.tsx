import type { ReactNode } from 'react'

import { masteryColor, masteryLabel } from '@/lib/format'

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-muted" role="status">
      <span
        aria-hidden
        className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent"
      />
      {label}
    </span>
  )
}

export function Loading({ label = 'Loading' }: { label?: string }) {
  return (
    <div className="flex items-center justify-center py-16">
      <Spinner label={label} />
    </div>
  )
}

export function ErrorNote({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message = error instanceof Error ? error.message : String(error)
  return (
    <div
      role="alert"
      className="rounded-lg border p-3 text-sm"
      style={{ borderColor: 'var(--danger)', color: 'var(--danger)' }}
    >
      <p className="font-medium">Something went wrong</p>
      <p className="mt-1 opacity-90">{message}</p>
      {onRetry && (
        <button type="button" className="btn mt-2" onClick={onRetry}>
          Try again
        </button>
      )}
    </div>
  )
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string
  description?: string
  action?: ReactNode
}) {
  return (
    <div
      className="rounded-xl border border-dashed p-8 text-center"
      style={{ borderColor: 'var(--border-strong)' }}
    >
      <p className="font-medium" style={{ color: 'var(--fg)' }}>
        {title}
      </p>
      {description && (
        <p className="mx-auto mt-1 max-w-md text-sm text-muted">{description}</p>
      )}
      {action && <div className="mt-4 flex justify-center">{action}</div>}
    </div>
  )
}

export function MasteryBar({ level, showLabel = true }: { level: number; showLabel?: boolean }) {
  const color = masteryColor(level)
  return (
    <div className="flex items-center gap-2">
      <div
        className="h-1.5 w-16 overflow-hidden rounded-full"
        style={{ background: 'var(--bg-inset)' }}
        role="meter"
        aria-valuenow={level}
        aria-valuemin={1}
        aria-valuemax={10}
        aria-label={`Mastery ${level} of 10`}
      >
        <div
          className="h-full rounded-full transition-all"
          style={{ width: `${(level / 10) * 100}%`, background: color }}
        />
      </div>
      {showLabel && (
        <span className="w-20 shrink-0 text-xs" style={{ color }}>
          {level}/10 {masteryLabel(level)}
        </span>
      )}
    </div>
  )
}

export function Badge({
  children,
  tone = 'default',
}: {
  children: ReactNode
  tone?: 'default' | 'success' | 'warning' | 'danger' | 'info' | 'accent'
}) {
  const color =
    tone === 'default'
      ? 'var(--fg-muted)'
      : tone === 'accent'
        ? 'var(--accent)'
        : `var(--${tone})`
  return (
    <span className="badge" style={{ color, borderColor: color }}>
      {children}
    </span>
  )
}

export function ProgressBar({
  value,
  total,
  label,
}: {
  value: number
  total: number
  label?: string
}) {
  const pct = total > 0 ? Math.min(100, (value / total) * 100) : 0
  return (
    <div className="space-y-1">
      {label && (
        <div className="flex justify-between text-xs text-muted">
          <span>{label}</span>
          <span>
            {value}/{total}
          </span>
        </div>
      )}
      <div
        className="h-1.5 overflow-hidden rounded-full"
        style={{ background: 'var(--bg-inset)' }}
      >
        <div
          className="h-full rounded-full transition-all duration-300"
          style={{ width: `${pct}%`, background: 'var(--accent)' }}
        />
      </div>
    </div>
  )
}

export function Modal({
  title,
  onClose,
  children,
  wide = false,
}: {
  title: string
  onClose: () => void
  children: ReactNode
  wide?: boolean
}) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto p-4 sm:items-center"
      style={{ background: 'rgb(0 0 0 / 0.55)' }}
      onClick={onClose}
      role="presentation"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`card my-8 w-full p-5 ${wide ? 'max-w-2xl' : 'max-w-md'}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-4 flex items-center justify-between gap-4">
          <h2 className="text-base font-semibold">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="btn px-2 py-1 text-xs"
          >
            Close
          </button>
        </div>
        {children}
      </div>
    </div>
  )
}
