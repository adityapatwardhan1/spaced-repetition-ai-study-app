import { useMemo, useState } from 'react'

import { ALL_MOODS } from './registry'
import { useTheme } from './ThemeProvider'
import type { Mood, Theme } from './types'

function Swatch({ theme, active, onPick }: { theme: Theme; active: boolean; onPick: () => void }) {
  const t = theme.tokens
  return (
    <button
      type="button"
      onClick={onPick}
      aria-pressed={active}
      title={theme.blurb}
      className="group flex w-full items-center gap-3 rounded-lg border p-2 text-left transition"
      style={{
        background: active ? 'var(--bg-elevated)' : 'transparent',
        borderColor: active ? 'var(--accent)' : 'var(--border)',
      }}
    >
      {/* Miniature of the theme itself, drawn with that theme's own tokens. */}
      <span
        aria-hidden
        className="flex h-9 w-12 shrink-0 flex-col justify-between overflow-hidden rounded border p-1"
        style={{ background: t.bg, borderColor: t['border-strong'] }}
      >
        <span className="flex gap-0.5">
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: t.accent }} />
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: t.success }} />
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: t.danger }} />
        </span>
        <span className="space-y-0.5">
          <span className="block h-1 w-full rounded" style={{ background: t.fg }} />
          <span className="block h-1 w-2/3 rounded" style={{ background: t['fg-subtle'] }} />
        </span>
      </span>
      <span className="min-w-0">
        <span className="block truncate text-sm font-medium" style={{ color: 'var(--fg)' }}>
          {theme.label}
        </span>
        <span className="block truncate text-xs" style={{ color: 'var(--fg-subtle)' }}>
          {theme.moods.join(' · ')}
        </span>
      </span>
    </button>
  )
}

export function ThemePicker({ onClose }: { onClose?: () => void }) {
  const { themeId, setTheme, themes, rotateDaily, setRotateDaily, rotateMood, setRotateMood } =
    useTheme()
  const [moodFilter, setMoodFilter] = useState<Mood | 'any'>('any')

  const { dark, light } = useMemo(() => {
    const matching =
      moodFilter === 'any' ? themes : themes.filter((t) => t.moods.includes(moodFilter))
    return {
      dark: matching.filter((t) => t.appearance === 'dark'),
      light: matching.filter((t) => t.appearance === 'light'),
    }
  }, [themes, moodFilter])

  return (
    <div className="space-y-4">
      <div>
        <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">
          Pick by mood
        </p>
        <div className="flex flex-wrap gap-1.5">
          {(['any', ...ALL_MOODS] as const).map((mood) => (
            <button
              key={mood}
              type="button"
              onClick={() => setMoodFilter(mood as Mood | 'any')}
              className="rounded-full border px-2.5 py-1 text-xs capitalize transition"
              style={{
                borderColor: moodFilter === mood ? 'var(--accent)' : 'var(--border)',
                background: moodFilter === mood ? 'var(--accent)' : 'transparent',
                color: moodFilter === mood ? 'var(--accent-fg)' : 'var(--fg-muted)',
              }}
            >
              {mood === 'high-contrast' ? 'contrast' : mood}
            </button>
          ))}
        </div>
      </div>

      {[
        { label: 'Dark', list: dark },
        { label: 'Light', list: light },
      ].map(
        ({ label, list }) =>
          list.length > 0 && (
            <div key={label}>
              <p className="mb-2 text-xs font-medium uppercase tracking-wide text-muted">
                {label}
              </p>
              <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                {list.map((theme) => (
                  <Swatch
                    key={theme.id}
                    theme={theme}
                    active={theme.id === themeId}
                    onPick={() => {
                      setTheme(theme.id)
                      onClose?.()
                    }}
                  />
                ))}
              </div>
            </div>
          ),
      )}

      <div className="space-y-2 border-t pt-3" style={{ borderColor: 'var(--border)' }}>
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={rotateDaily}
            onChange={(e) => setRotateDaily(e.target.checked)}
            className="accent-current"
            style={{ accentColor: 'var(--accent)' }}
          />
          <span style={{ color: 'var(--fg)' }}>Surprise me daily</span>
        </label>
        {rotateDaily && (
          <label className="flex items-center gap-2 text-xs text-muted">
            within mood
            <select
              value={rotateMood}
              onChange={(e) => setRotateMood(e.target.value as Mood | 'any')}
              className="rounded border px-1.5 py-0.5 text-xs"
              style={{
                background: 'var(--bg-inset)',
                borderColor: 'var(--border)',
                color: 'var(--fg)',
              }}
            >
              <option value="any">any</option>
              {ALL_MOODS.map((mood) => (
                <option key={mood} value={mood}>
                  {mood}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
    </div>
  )
}
