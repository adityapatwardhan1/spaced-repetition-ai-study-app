/** Every theme must supply every token. A missing token means an unstyled
 *  element somewhere, so the contract is enforced by a test rather than by
 *  hoping CSS falls back sensibly. */
export const TOKEN_NAMES = [
  'bg',
  'bg-elevated',
  'bg-inset',
  'fg',
  'fg-muted',
  'fg-subtle',
  'border',
  'border-strong',
  'accent',
  'accent-fg',
  'accent-muted',
  'success',
  'warning',
  'danger',
  'info',
  'code-keyword',
  'code-string',
  'code-number',
] as const

export type TokenName = (typeof TOKEN_NAMES)[number]

/** Tokens that render text and therefore must clear both the contrast floor and
 *  the brown ban. */
export const TEXT_TOKENS: TokenName[] = ['fg', 'fg-muted', 'fg-subtle']

export type Mood = 'calm' | 'focus' | 'high-contrast' | 'vivid' | 'soft'

export type Appearance = 'dark' | 'light'

export interface Theme {
  id: string
  label: string
  appearance: Appearance
  moods: Mood[]
  /** Short note on the feel of the theme, shown in the picker. */
  blurb: string
  tokens: Record<TokenName, string>
}
