import { describe, expect, it } from 'vitest'

import { contrastRatio, isBrownish, oklchOf } from './color'
import { ALL_MOODS, BROWN_BAN_EXCEPTIONS, DEFAULT_DARK, DEFAULT_LIGHT, EXCLUDED_THEMES, THEMES } from './registry'
import { TEXT_TOKENS, TOKEN_NAMES } from './types'

const AA_NORMAL = 4.5
const AA_LARGE = 3.0

describe('theme registry', () => {
  it('has both dark and light options and unique ids', () => {
    const ids = THEMES.map((t) => t.id)
    expect(new Set(ids).size).toBe(ids.length)
    expect(THEMES.filter((t) => t.appearance === 'dark').length).toBeGreaterThanOrEqual(8)
    expect(THEMES.filter((t) => t.appearance === 'light').length).toBeGreaterThanOrEqual(5)
  })

  it('exposes valid defaults', () => {
    expect(THEMES.find((t) => t.id === DEFAULT_DARK)?.appearance).toBe('dark')
    expect(THEMES.find((t) => t.id === DEFAULT_LIGHT)?.appearance).toBe('light')
  })

  it.each(THEMES)('$label fills every token with a valid hex', (theme) => {
    for (const token of TOKEN_NAMES) {
      const value = theme.tokens[token]
      expect(value, `${theme.id} is missing --${token}`).toBeTruthy()
      expect(value, `${theme.id} --${token} is not a 6-digit hex`).toMatch(/^#[0-9a-f]{6}$/i)
    }
  })

  it.each(THEMES)('$label tags at least one known mood', (theme) => {
    expect(theme.moods.length).toBeGreaterThan(0)
    for (const mood of theme.moods) {
      expect(ALL_MOODS).toContain(mood)
    }
  })

  // Body text must be comfortably readable, not just technically visible.
  it.each(THEMES)('$label meets WCAG AA for text on every surface', (theme) => {
    const surfaces = ['bg', 'bg-elevated', 'bg-inset'] as const
    for (const token of TEXT_TOKENS) {
      for (const surface of surfaces) {
        const ratio = contrastRatio(theme.tokens[token], theme.tokens[surface])
        expect(
          ratio,
          `${theme.id}: --${token} on --${surface} is ${ratio.toFixed(2)}:1, needs ${AA_NORMAL}:1`,
        ).toBeGreaterThanOrEqual(AA_NORMAL)
      }
    }
  })

  it.each(THEMES)('$label keeps accents and status colours legible', (theme) => {
    // Accents and status colours label things rather than carry paragraphs, so
    // the large-text threshold is the right bar here.
    const decorative = [
      'accent',
      'success',
      'warning',
      'danger',
      'info',
      'code-keyword',
      'code-string',
      'code-number',
    ] as const
    for (const token of decorative) {
      const ratio = contrastRatio(theme.tokens[token], theme.tokens.bg)
      expect(
        ratio,
        `${theme.id}: --${token} on --bg is ${ratio.toFixed(2)}:1, needs ${AA_LARGE}:1`,
      ).toBeGreaterThanOrEqual(AA_LARGE)
    }
  })

  it.each(THEMES)('$label has readable text on its accent fill', (theme) => {
    const ratio = contrastRatio(theme.tokens['accent-fg'], theme.tokens.accent)
    expect(
      ratio,
      `${theme.id}: --accent-fg on --accent is ${ratio.toFixed(2)}:1`,
    ).toBeGreaterThanOrEqual(AA_LARGE)
  })

  // The explicit "no brown text" requirement, enforced in OKLCH so it catches
  // muddy colours regardless of how they were written. Monokai Dark is a
  // documented exception — its comment grey is classically olive-brown.
  it.each(THEMES.filter((t) => !BROWN_BAN_EXCEPTIONS.has(t.id)))(
    '$label uses no brown text',
    (theme) => {
      for (const token of TEXT_TOKENS) {
        const value = theme.tokens[token]
        const { l, c, h } = oklchOf(value)
        expect(
          isBrownish(value),
          `${theme.id}: --${token} (${value}) is brown - oklch(${l.toFixed(2)} ${c.toFixed(
            3,
          )} ${h.toFixed(0)})`,
        ).toBe(false)
      }
    },
  )

  it.each(THEMES.filter((t) => !BROWN_BAN_EXCEPTIONS.has(t.id)))(
    '$label uses no brown accents or status colours',
    (theme) => {
      const colourful = ['accent', 'success', 'warning', 'danger', 'info'] as const
      for (const token of colourful) {
        const value = theme.tokens[token]
        expect(
          isBrownish(value),
          `${theme.id}: --${token} (${value}) reads as brown`,
        ).toBe(false)
      }
    },
  )

  it('keeps Monokai Dark as an explicit brown-ban exception', () => {
    expect(BROWN_BAN_EXCEPTIONS.has('monokai-dark')).toBe(true)
    expect(THEMES.find((t) => t.id === 'monokai-dark')).toBeTruthy()
  })

  it('documents why the brown-heavy classics were left out', () => {
    const excludedIds = EXCLUDED_THEMES.map((t) => t.id)
    for (const id of excludedIds) {
      expect(THEMES.find((t) => t.id === id)).toBeUndefined()
    }
    expect(excludedIds).toContain('gruvbox-dark')
    expect(excludedIds).toContain('solarized-dark')
  })
})

describe('brown detection', () => {
  it('flags the palettes this rule exists to keep out', () => {
    expect(isBrownish('#ebdbb2')).toBe(true) // gruvbox fg, the canonical offender
    expect(isBrownish('#a89984')).toBe(true) // gruvbox fg4
    expect(isBrownish('#7c6f64')).toBe(true) // gruvbox bg4
    expect(isBrownish('#d5c4a1')).toBe(true) // gruvbox fg2, a light tan
    expect(isBrownish('#8b6914')).toBe(true) // goldenrod
    expect(isBrownish('#654321')).toBe(true) // plain brown
  })

  it('treats greys as grey regardless of their unstable hue angle', () => {
    for (const grey of ['#808080', '#2e3440', '#d4d4d4', '#161b22', '#fafafa']) {
      expect(isBrownish(grey), `${grey} should not be brown`).toBe(false)
    }
  })

  it('allows true oranges, which sit in the same hue band', () => {
    expect(isBrownish('#c2410c')).toBe(false)
    expect(isBrownish('#b8500f')).toBe(false)
    expect(isBrownish('#fe640b')).toBe(false)
    expect(isBrownish('#ff9e64')).toBe(false)
  })

  it('allows pale golds, other hues, and neutral greys', () => {
    expect(isBrownish('#ffe9a8')).toBe(false) // cream, too light to read as mud
    expect(isBrownish('#f9e2af')).toBe(false) // catppuccin yellow
    expect(isBrownish('#657b83')).toBe(false) // solarized base00 is grey-blue
    expect(isBrownish('#9aa5ce')).toBe(false) // blue-grey
    expect(isBrownish('#808080')).toBe(false) // achromatic
    expect(isBrownish('#f7768e')).toBe(false) // pink
  })
})
