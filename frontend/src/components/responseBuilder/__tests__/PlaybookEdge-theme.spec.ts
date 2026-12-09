/**
 * DE-4 in both themes: the run's path is drawn with `color-mix(--success-color 70%, --rb-fg-3)`, and `--rb-fg-3` is
 * the theme's `--fg-tertiary-color` mixed toward `--fg-default-color` (RB-32: 85% in light mode, 65% in dark, read
 * from tokens.scss). This resolves the variables from CoPilot's own theme store, light and dark, mixes them as the
 * browser does (`in srgb`: a straight mix of the encoded channels), and checks the taken stroke stands out from the
 * canvas and the card surface (WCAG 1.4.11, 3:1 for a graphic) and from an idle edge's grey.
 * If a theme stops defining a variable, or a palette change washes the path out, this fails.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { createPinia, setActivePinia } from "pinia"
import { beforeEach, describe, expect, it } from "vitest"
import { useThemeStore } from "@/stores/theme"
import { ThemeNameEnum } from "@/types/theme"

type Rgb = [number, number, number]

function parseColor(value: string | undefined): Rgb | null {
	if (!value) return null
	const v = value.trim()
	const hex = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(v)
	if (hex) {
		const h = hex[1].length === 3 ? [...hex[1]].map(c => c + c).join("") : hex[1]
		return [0, 2, 4].map(i => Number.parseInt(h.slice(i, i + 2), 16)) as Rgb
	}
	const fn = /^rgba?\(\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)/i.exec(v)
	return fn ? [Number(fn[1]), Number(fn[2]), Number(fn[3])] : null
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

/** Euclidean distance in encoded RGB: a crude but stable "visibly a different colour" check. */
function distance(a: Rgb, b: Rgb): number {
	return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])
}

const EDGE_SRC = readFileSync(join(__dirname, "..", "PlaybookEdge.vue"), "utf-8")
const TOKENS_SRC = readFileSync(join(__dirname, "..", "tokens.scss"), "utf-8")
const INK_MIX = /--rb-fg-3: color-mix\(in srgb, var\(--fg-tertiary-color\) (\d+)%, var\(--fg-default-color\)\);/

/** The share of the tertiary ink in `--rb-fg-3`, from the block for `selector` in tokens.scss. */
function inkShare(selector: string): number | null {
	const at = TOKENS_SRC.indexOf(`${selector} {`)
	if (at < 0) return null
	const m = INK_MIX.exec(TOKENS_SRC.slice(at, TOKENS_SRC.indexOf("\n}", at)))
	return m ? Number(m[1]) / 100 : null
}

beforeEach(() => {
	setActivePinia(createPinia())
})

describe("dE-4: the taken path in both themes", () => {
	it("the taken stroke is the success colour mixed 70% with --rb-fg-3, the tertiary ink mixed toward the foreground", () => {
		expect(EDGE_SRC).toContain('const TAKEN_STROKE = "color-mix(in srgb, var(--success-color) 70%, var(--rb-fg-3))"')
		expect(TOKENS_SRC).toMatch(/\.rb-scope \{[\s\S]*?--rb-fg-3: color-mix\(in srgb, var\(--fg-tertiary-color\) 85%, var\(--fg-default-color\)\);/)
		// the dark-mode block may strengthen the ink (RB-32: 65%), but never redefines the success colour
		const dark = /html\.theme-dark \.rb-scope \{([\s\S]*?)\n\}/.exec(TOKENS_SRC)?.[1] ?? ""
		expect(dark).not.toMatch(/--success-color/)
		expect(inkShare(".rb-scope")).toBe(0.85)
		expect(inkShare("html.theme-dark .rb-scope")).toBe(0.65)
	})

	for (const [mode, selector] of [
		[ThemeNameEnum.Light, ".rb-scope"],
		[ThemeNameEnum.Dark, "html.theme-dark .rb-scope"]
	] as const) {
		it(`${mode}: the variables resolve, and the taken stroke reads against the canvas, the card and an idle edge`, () => {
			const theme = useThemeStore()
			theme.setTheme(mode)
			const style = theme.style
			const success = parseColor(style["success-color"])
			const tertiary = parseColor(style["fg-tertiary-color"])
			const fg = parseColor(style["fg-default-color"])
			const share = inkShare(selector)
			const canvas = parseColor(style["bg-secondary-color"])
			const surface = parseColor(style["bg-default-color"])
			expect(success, "--success-color").not.toBeNull()
			expect(tertiary, "--fg-tertiary-color").not.toBeNull()
			expect(fg, "--fg-default-color").not.toBeNull()
			expect(share, "--rb-fg-3's mix in tokens.scss").not.toBeNull()
			expect(canvas, "--bg-secondary-color").not.toBeNull()
			expect(surface, "--bg-default-color").not.toBeNull()
			if (!success || !tertiary || !fg || !canvas || !surface || share === null) return
			const ink = mix(tertiary, fg, share)
			const taken = mix(success, ink, 0.7)
			expect(contrast(taken, canvas)).toBeGreaterThanOrEqual(3)
			expect(contrast(taken, surface)).toBeGreaterThanOrEqual(3)
			// an idle edge is drawn in the tertiary ink: the taken path must not be the same grey
			expect(distance(taken, ink)).toBeGreaterThan(60)
		})
	}

	it("the two themes give the path different colours (the variables follow the mode)", () => {
		const theme = useThemeStore()
		theme.setTheme(ThemeNameEnum.Light)
		const light = theme.style["success-color"]
		theme.setTheme(ThemeNameEnum.Dark)
		expect(theme.style["success-color"]).not.toBe(light)
	})
})
