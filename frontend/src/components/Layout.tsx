import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet } from 'react-router-dom'

import { ThemePicker, useTheme } from '@/themes'

function ThemeButton() {
  const [open, setOpen] = useState(false)
  const { theme } = useTheme()
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const onPointer = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <div ref={rootRef} className="relative">
      <button
        type="button"
        className="btn px-2.5 py-1.5 text-xs"
        onClick={() => setOpen((v) => !v)}
        title="Change theme"
        aria-expanded={open}
        aria-haspopup="dialog"
      >
        <span
          aria-hidden
          className="h-3 w-3 rounded-full border"
          style={{ background: theme.tokens.accent, borderColor: 'var(--border-strong)' }}
        />
        {theme.label}
        <span aria-hidden className="text-[10px] opacity-60">
          {open ? '▴' : '▾'}
        </span>
      </button>

      {open && (
        <div
          role="dialog"
          aria-label="Theme"
          className="card absolute right-0 top-full z-50 mt-2 max-h-[min(70vh,32rem)] w-[min(calc(100vw-2rem),22rem)] overflow-y-auto p-3 shadow-lg sm:w-[28rem]"
          style={{
            background: 'var(--bg-elevated)',
            borderColor: 'var(--border-strong)',
          }}
        >
          <ThemePicker onClose={() => setOpen(false)} />
        </div>
      )}
    </div>
  )
}

export function Layout() {
  return (
    <div className="min-h-screen">
      <header
        className="sticky top-0 z-40 border-b backdrop-blur"
        style={{ background: 'color-mix(in srgb, var(--bg) 88%, transparent)' }}
      >
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
          <Link to="/" className="flex items-center gap-2">
            <span
              aria-hidden
              className="grid h-7 w-7 place-items-center rounded-lg text-sm font-bold"
              style={{ background: 'var(--accent)', color: 'var(--accent-fg)' }}
            >
              S
            </span>
            <span className="font-semibold">Study</span>
          </Link>

          <nav className="flex items-center gap-1 text-sm">
            <NavLink
              to="/"
              end
              className="rounded-md px-2.5 py-1.5"
              style={({ isActive }) => ({
                background: isActive ? 'var(--bg-elevated)' : 'transparent',
                color: isActive ? 'var(--fg)' : 'var(--fg-muted)',
              })}
            >
              Study sets
            </NavLink>
            <ThemeButton />
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6">
        <Outlet />
      </main>
    </div>
  )
}
