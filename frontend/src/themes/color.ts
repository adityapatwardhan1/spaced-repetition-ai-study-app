/** Colour maths for the theme contract tests and the picker previews. */

export interface Rgb {
  r: number
  g: number
  b: number
}

export interface Oklch {
  l: number
  c: number
  h: number
}

export function hexToRgb(hex: string): Rgb {
  const clean = hex.replace('#', '')
  const full =
    clean.length === 3
      ? clean
          .split('')
          .map((ch) => ch + ch)
          .join('')
      : clean
  if (!/^[0-9a-f]{6}$/i.test(full)) {
    throw new Error(`Not a hex colour: ${hex}`)
  }
  return {
    r: parseInt(full.slice(0, 2), 16) / 255,
    g: parseInt(full.slice(2, 4), 16) / 255,
    b: parseInt(full.slice(4, 6), 16) / 255,
  }
}

function toLinear(channel: number): number {
  return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
}

/** WCAG relative luminance. */
export function luminance(hex: string): number {
  const { r, g, b } = hexToRgb(hex)
  return 0.2126 * toLinear(r) + 0.7152 * toLinear(g) + 0.0722 * toLinear(b)
}

export function contrastRatio(a: string, b: string): number {
  const la = luminance(a)
  const lb = luminance(b)
  const lighter = Math.max(la, lb)
  const darker = Math.min(la, lb)
  return (lighter + 0.05) / (darker + 0.05)
}

/** sRGB hex to OKLCH. Hue is in degrees, chroma is unbounded but ~0-0.4 in gamut. */
export function oklchOf(hex: string): Oklch {
  const { r, g, b } = hexToRgb(hex)
  const lr = toLinear(r)
  const lg = toLinear(g)
  const lb = toLinear(b)

  const l_ = Math.cbrt(0.4122214708 * lr + 0.5363325363 * lg + 0.0514459929 * lb)
  const m_ = Math.cbrt(0.2119034982 * lr + 0.6806995451 * lg + 0.1073969566 * lb)
  const s_ = Math.cbrt(0.0883024619 * lr + 0.2817188376 * lg + 0.6299787005 * lb)

  const L = 0.2104542553 * l_ + 0.793617785 * m_ - 0.0040720468 * s_
  const A = 1.9779984951 * l_ - 2.428592205 * m_ + 0.4505937099 * s_
  const B = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.808675766 * s_

  const c = Math.sqrt(A * A + B * B)
  let h = (Math.atan2(B, A) * 180) / Math.PI
  if (h < 0) h += 360

  return { l: L, c, h }
}

/**
 * Brown detection.
 *
 * Brown is not a hue of its own. It is orange-through-yellow that lacks the
 * chroma to read as orange at its lightness, which is why measuring hue alone
 * does not work: #b8500f (a real orange) and #8b6914 (goldenrod mud) sit only
 * 40 degrees apart, but their chroma differs by 50%.
 *
 * So within the amber band we require a colour to be vivid *enough for how dark
 * it is*. The chroma floor falls as lightness rises, because a pale colour needs
 * less saturation to still read as yellow rather than as tan.
 */
export const BROWN_HUE_MIN = 40
export const BROWN_HUE_MAX = 100
/** Above this lightness a colour reads as cream or pale gold, never as mud. */
export const BROWN_LIGHTNESS_ESCAPE = 0.9

/** Below this chroma a colour is grey; its hue angle is numerically unstable
 *  and meaningless, so it must be excluded before any hue test. */
export const ACHROMATIC_CHROMA = 0.015

const CHROMA_FLOOR_AT_MID = 0.13
const CHROMA_FLOOR_REFERENCE_L = 0.55
const CHROMA_FLOOR_SLOPE = 0.176

/** Minimum chroma an amber-band colour needs at this lightness to avoid reading as brown. */
export function vividnessFloor(lightness: number): number {
  return CHROMA_FLOOR_AT_MID - CHROMA_FLOOR_SLOPE * (lightness - CHROMA_FLOOR_REFERENCE_L)
}

export function isBrownish(hex: string): boolean {
  const { l, c, h } = oklchOf(hex)
  if (c < ACHROMATIC_CHROMA) return false // grey, not brown
  if (h < BROWN_HUE_MIN || h > BROWN_HUE_MAX) return false
  if (l > BROWN_LIGHTNESS_ESCAPE) return false
  return c < vividnessFloor(l)
}
