import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'

import { DEFAULT_DARK, DEFAULT_LIGHT, THEMES, THEMES_BY_ID } from './registry'
import type { Mood, Theme } from './types'

const STORAGE_KEY = 'study.theme'
const ROTATE_KEY = 'study.theme.rotate'
const ROTATE_MOOD_KEY = 'study.theme.rotateMood'
const ROTATE_DATE_KEY = 'study.theme.rotateDate'

interface ThemeContextValue {
  theme: Theme
  themeId: string
  setTheme: (id: string) => void
  themes: Theme[]
  rotateDaily: boolean
  setRotateDaily: (on: boolean) => void
  rotateMood: Mood | 'any'
  setRotateMood: (mood: Mood | 'any') => void
}

const ThemeContext = createContext<ThemeContextValue | null>(null)

function systemDefault(): string {
  const prefersDark =
    typeof window !== 'undefined' &&
    window.matchMedia?.('(prefers-color-scheme: dark)').matches
  return prefersDark ? DEFAULT_DARK : DEFAULT_LIGHT
}

function readStoredTheme(): string {
  if (typeof localStorage === 'undefined') return systemDefault()
  const stored = localStorage.getItem(STORAGE_KEY)
  return stored && THEMES_BY_ID[stored] ? stored : systemDefault()
}

function today(): string {
  return new Date().toISOString().slice(0, 10)
}

/** Deterministic pick per day, so the theme is stable within a day but differs
 *  between days rather than changing on every reload. */
function pickForToday(pool: Theme[], seed: string): Theme {
  let hash = 0
  for (let i = 0; i < seed.length; i++) {
    hash = (hash * 31 + seed.charCodeAt(i)) | 0
  }
  return pool[Math.abs(hash) % pool.length]
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [themeId, setThemeId] = useState<string>(readStoredTheme)
  const [rotateDaily, setRotate] = useState<boolean>(
    () => localStorage.getItem(ROTATE_KEY) === 'true',
  )
  const [rotateMood, setMood] = useState<Mood | 'any'>(
    () => (localStorage.getItem(ROTATE_MOOD_KEY) as Mood | null) ?? 'any',
  )

  // Daily rotation runs once per calendar day, before the theme is applied.
  useEffect(() => {
    if (!rotateDaily) return
    if (localStorage.getItem(ROTATE_DATE_KEY) === today()) return
    const pool =
      rotateMood === 'any' ? THEMES : THEMES.filter((t) => t.moods.includes(rotateMood))
    if (pool.length === 0) return
    const picked = pickForToday(pool, today())
    localStorage.setItem(ROTATE_DATE_KEY, today())
    setThemeId(picked.id)
  }, [rotateDaily, rotateMood])

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', themeId)
    localStorage.setItem(STORAGE_KEY, themeId)
  }, [themeId])

  // Follow the OS only while the user has never chosen a theme themselves.
  useEffect(() => {
    if (localStorage.getItem(STORAGE_KEY)) return
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => setThemeId(media.matches ? DEFAULT_DARK : DEFAULT_LIGHT)
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])

  const setTheme = useCallback((id: string) => {
    if (!THEMES_BY_ID[id]) return
    setThemeId(id)
  }, [])

  const setRotateDaily = useCallback((on: boolean) => {
    setRotate(on)
    localStorage.setItem(ROTATE_KEY, String(on))
    if (on) localStorage.removeItem(ROTATE_DATE_KEY)
  }, [])

  const setRotateMood = useCallback((mood: Mood | 'any') => {
    setMood(mood)
    localStorage.setItem(ROTATE_MOOD_KEY, mood)
    localStorage.removeItem(ROTATE_DATE_KEY)
  }, [])

  const value = useMemo<ThemeContextValue>(
    () => ({
      theme: THEMES_BY_ID[themeId] ?? THEMES_BY_ID[DEFAULT_DARK],
      themeId,
      setTheme,
      themes: THEMES,
      rotateDaily,
      setRotateDaily,
      rotateMood,
      setRotateMood,
    }),
    [themeId, setTheme, rotateDaily, setRotateDaily, rotateMood, setRotateMood],
  )

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext)
  if (!ctx) throw new Error('useTheme must be used inside a ThemeProvider')
  return ctx
}
