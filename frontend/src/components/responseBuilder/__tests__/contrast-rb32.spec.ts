/**
 * RB-32 (e): small tertiary text (`--rb-fg-3`) reads at least 4.5:1 (WCAG 1.4.3) on every builder surface, in light
 * and dark mode. The token is the theme's tertiary ink mixed toward the foreground inside the builder's own scope
 * (tokens.scss; CoPilot's theme tokens are untouched). This parses the mix from tokens.scss, resolves the variables
 * from CoPilot's theme store in each mode, mixes as the browser does (`in srgb`), and checks the contrast on the
 * surface, the canvas, the sunken fill, the hover fill over each and a selected (primary-tinted) row such as the
 * catalogue's (CatalogRow: primary 10% on the surface; chips: 14%); it also checks the hierarchy (still weaker than
 * `--rb-fg-2`) and that the theme's raw tertiary ink would have failed (so the mix is what makes it pass).
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it } from "vitest"
import { useThemeStore } from "@/stores/theme"
import { ThemeNameEnum } from "@/types/theme"

type Rgba = [number, number, number, number]
type Rgb = [number, number, number]

function parseColor(value: string | undefined): Rgba | null {
	if (!value) return null
	const v = value.trim()
	const hex = /^#([0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(v)
	if (hex) {
		const raw = hex[1].length <= 4 ? [...hex[1]].map(c => c + c).join("") : hex[1]
		const ch = [0, 2, 4, 6].map(i => (i < raw.length ? Number.parseInt(raw.slice(i, i + 2), 16) : 255))
		return [ch[0], ch[1], ch[2], ch[3] / 255]
	}
	const fn = /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+%?)\s*)?\)$/i.exec(v)
	if (!fn) return null
	const a = fn[4] === undefined ? 1 : fn[4].endsWith("%") ? Number.parseFloat(fn[4]) / 100 : Number(fn[4])
	return [Number(fn[1]), Number(fn[2]), Number(fn[3]), a]
}

/** A translucent colour painted over an opaque one. */
function over(top: Rgba, under: Rgb): Rgb {
	const a = top[3]
	return [0, 1, 2].map(i => top[i] * a + under[i] * (1 - a)) as Rgb
}
function opaque(c: Rgba): Rgb {
	return [c[0], c[1], c[2]]
}
/** `color-mix(in srgb, a p%, b)`: each encoded channel mixed straight. */
function mix(a: Rgb, b: Rgb, p: number): Rgb {
	return a.map((c, i) => c * p + b[i] * (1 - p)) as Rgb
}
function luminance(c: Rgb): number {
	const lin = c.map(v => {
		const s = v / 255
		return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
	})
	return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]
}
function contrast(a: Rgb, b: Rgb): number {
	const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
	return (hi + 0.05) / (lo + 0.05)
}

const TOKENS_SRC = readFileSync(join(__dirname, "..", "tokens.scss"), "utf-8")
const MIX = /--rb-fg-3:\s*color-mix\(in srgb, var\(--fg-tertiary-color\) (\d+(?:\.\d+)?)%, var\(--fg-default-color\)\);/

function blockOf(selector: string): string {
	const at = TOKENS_SRC.indexOf(`${selector} {`)
	return at < 0 ? "" : TOKENS_SRC.slice(at, TOKENS_SRC.indexOf("\n}", at))
}
function mixShare(selector: string): number | null {
	const m = MIX.exec(blockOf(selector))
	return m ? Number(m[1]) / 100 : null
}

beforeEach(() => {
	setActivePinia(createPinia())
})

describe("rB-32: --rb-fg-3 reads at least 4.5:1 on every builder surface", () => {
	it("tokens.scss mixes the tertiary ink toward the foreground, more in dark mode", () => {
		const light = mixShare(".rb-scope")
		const dark = mixShare("html.theme-dark .rb-scope")
		expect(light).toBe(0.85)
		expect(dark).toBe(0.65)
	})

	const MODES = [
		[ThemeNameEnum.Light, ".rb-scope"],
		[ThemeNameEnum.Dark, "html.theme-dark .rb-scope"]
	] as const

	for (const [mode, selector] of MODES) {
		it(`${mode}: small tertiary text passes 4.5:1 on surface, canvas, sunken, hover and primary tints, and stays below --rb-fg-2`, () => {
			const theme = useThemeStore()
			theme.setTheme(mode)
			const style = theme.style
			const read = (name: string) => {
				const c = parseColor(style[name])
				expect(c, `--${name}`).not.toBeNull()
				return c as Rgba
			}
			const tertiary = opaque(read("fg-tertiary-color"))
			const fg = opaque(read("fg-default-color"))
			const fg2 = opaque(read("fg-secondary-color"))
			const surface = opaque(read("bg-default-color"))
			const canvas = opaque(read("bg-secondary-color"))
			const sunken = over(read("bg-tertiary-color"), surface)
			const hover = read("hover-color")
			const primary = opaque(read("primary-color"))
			const p = mixShare(selector)
			expect(p, "the mix in tokens.scss").not.toBeNull()
			const fg3 = mix(tertiary, fg, p ?? 1)

			const surfaces: [string, Rgb][] = [
				["surface", surface],
				["canvas", canvas],
				["sunken", sunken],
				["hover on surface", over(hover, surface)],
				["hover on canvas", over(hover, canvas)],
				["hover on sunken", over(hover, sunken)],
				// a selected catalogue row (CatalogRow .rb-cat-row selected: color-mix(primary 10%, --rb-surface)) and the 14% tint
				["selected (primary 10% on surface)", mix(primary, surface, 0.1)],
				["primary tint 14% on surface", mix(primary, surface, 0.14)]
			]
			for (const [name, bg] of surfaces) {
				expect(contrast(fg3, bg), `${mode} ${name}`).toBeGreaterThanOrEqual(4.5)
			}
			// the hierarchy holds: tertiary text is still the weakest ink
			expect(contrast(fg3, surface)).toBeLessThan(contrast(fg2, surface))
			// and the theme's raw tertiary would fail somewhere: the builder's mix is what makes small text readable
			expect(Math.min(...surfaces.map(([, bg]) => contrast(tertiary, bg)))).toBeLessThan(4.5)
		})
	}
})
