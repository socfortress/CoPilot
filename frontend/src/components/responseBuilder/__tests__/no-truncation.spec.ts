/**
 * The Response Builder's no-truncation guard (SOAR_BUILDER_DESIGN.md section 9). It reads every .vue, .ts
 * and .scss file under components/responseBuilder and views/responseBuilder and fails on anything that
 * cuts text, hides it without a visible way back, shrinks it below 11px, or reads an undefined variable.
 *
 * Two deviations from the spec's wording, on purpose:
 * - Files are read with node:fs, not import.meta.glob(?raw): vitest's css-disable plugin turns every
 *   `.scss?raw` import into an empty string, so tokens.scss would never be checked.
 * - `__tests__/` directories are skipped (this file included): tests must spell out banned strings.
 *
 * A rule is waived on a line that carries its marker: `rb-allow-slice:` (a slice that is not display
 * truncation), `rb-clamp: show-more` (a collapse next to a visible toggle), `rb-clip:` (a clip that hides
 * no text), `rb-nowrap:` and `rb-cap:`.
 */
import { readdirSync, readFileSync } from "node:fs"
import { join, relative } from "node:path"
import { describe, expect, it } from "vitest"
import { WIDE_SELECT } from "../selectMenu"

const SRC = join(__dirname, "../../..")
const DIRS = [join(__dirname, ".."), join(__dirname, "../../../views/responseBuilder")]

// Variables CoPilot's theme declares on <html> (theme/index.ts getCssVars); keep in step with it.
const THEME_VAR =
	/^(?:(?:bg-(?:body|sidebar|default|secondary|tertiary)|fg-(?:default|secondary|tertiary)|primary|success|warning|error|info|border|hover|extra[1-4])-color(?:-rgb)?|font-family(?:-mono|-display)?|font-size|line-height|border-radius(?:-small)?|bezier-ease|toolbar-height)$/

interface Rule {
	name: string
	re: RegExp
	markers?: string[]
	/** Files (src-relative, forward slashes) the rule does not apply to. */
	except?: (path: string) => boolean
	/** Files the rule applies to; every file when absent. */
	only?: (path: string) => boolean
}

const RULES: Rule[] = [
	// CSS and the camelCase spelling of JS style objects (an edge's labelStyle, an inline :style).
	{ name: "text-overflow: ellipsis", re: /text-?overflow[^\w:]*:\W*ellipsis/i },
	{ name: "ellipsis component or prop", re: /\bNEllipsis\b|<n-ellipsis|[\s{,]ellipsis\s*:|:ellipsis\b/ },
	{ name: "display slice", re: /\.(?:slice|substring)\(\s*0\s*,|\.substr\(/, markers: ["rb-allow-slice:"] },
	// never allowed, marker or not: the browser draws its own "…" at the cut (collapse with a max-height cap + fade)
	{ name: "line-clamp", re: /line-?clamp/i, markers: [] },
	{ name: "banned theme variable", re: /--bg-color(?![\w-])|--text-color/ },
	{ name: "text ending in an ellipsis", re: /…\s*["'`<]|\{…\}|\.{3}["'`<]|…\s*$/ },
	// A template text node can end a line with "..." (spread syntax is never followed by a line end).
	{ name: "text ending in an ellipsis", re: /\.{3}\s*$/, only: p => p.endsWith(".vue") },
	{ name: "raw HTML", re: /v-html|innerHTML|outerHTML|insertAdjacentHTML/ },
	{
		name: "font below 11px",
		re: /font-size\s*:\s*(?:\d|10)(?:\.\d+)?px\b|fontSize\s*:\s*["']?(?:\d|10)(?:\.\d+)?px|fontSize\s*:\s*["']?(?:\d|10)(?:\.\d+)?(?:px)?["']?\s*[,}]/
	},
	{
		name: "broken icon name",
		re: /carbon:(?:virus-scan|bug|compliance|dry-weather)(?![\w-])/,
		except: p => p.endsWith("components/responseBuilder/icons.ts")
	},
	{
		name: "overflow hidden or clip",
		re: /overflow(?:-?[xyXY])?\s*:\s*["']?(?:hidden|clip)/,
		markers: ["rb-clip:", "rb-clamp: show-more"]
	},
	{ name: "white-space: nowrap", re: /white-space\s*:\s*nowrap/, markers: ["rb-nowrap:"] },
	{ name: "max-height", re: /max-height|maxHeight/, markers: ["rb-clamp: show-more", "rb-cap:"] },
	{ name: "truncating utility class", re: /class="[^"]*\b(?:truncate|text-ellipsis|line-clamp-\d+|whitespace-nowrap)\b/ }
]

function declaredIn(text: string): Set<string> {
	const out = new Set<string>()
	for (const m of text.matchAll(/(--[\w-]+)\s*:/g)) out.add(m[1])
	for (const m of text.matchAll(/["'](--[\w-]+)["']/g)) out.add(m[1])
	return out
}

/** Every rule broken by `text`, as "path:line: rule". */
function scan(path: string, text: string, tokens: Set<string>): string[] {
	const out: string[] = []
	const local = declaredIn(text)
	text.split(/\r?\n/).forEach((line, i) => {
		for (const rule of RULES) {
			if (rule.except?.(path)) continue
			if (rule.only && !rule.only(path)) continue
			if (!rule.re.test(line)) continue
			if (rule.markers?.some(m => line.includes(m))) continue
			out.push(`${path}:${i + 1}: ${rule.name}`)
		}
		for (const m of line.matchAll(/var\(\s*--([\w-]+)/g)) {
			const name = m[1]
			const full = `--${name}`
			if (local.has(full) || tokens.has(full) || THEME_VAR.test(name) || name.startsWith("vf-") || name.startsWith("n-")) continue
			out.push(`${path}:${i + 1}: undeclared variable ${full}`)
		}
	})
	return out
}

function builderFiles(): [string, string][] {
	const files: [string, string][] = []
	for (const dir of DIRS) {
		for (const entry of readdirSync(dir, { recursive: true }) as string[]) {
			const rel = String(entry).replace(/\\/g, "/")
			if (rel.split("/").includes("__tests__")) continue
			if (!/\.(?:vue|ts|scss)$/.test(rel)) continue
			const abs = join(dir, rel)
			files.push([relative(SRC, abs).replace(/\\/g, "/"), readFileSync(abs, "utf8")])
		}
	}
	return files.sort((a, b) => a[0].localeCompare(b[0]))
}

const FILES = builderFiles()
const TOKENS = declaredIn(FILES.find(([p]) => p.endsWith("responseBuilder/tokens.scss"))?.[1] ?? "")

describe("no-truncation guard: inventory", () => {
	it("reads every builder file, the stylesheet included", () => {
		const paths = FILES.map(([p]) => p)
		for (const name of [
			"components/responseBuilder/tokens.scss",
			"components/responseBuilder/icons.ts",
			"components/responseBuilder/blockView.ts",
			"components/responseBuilder/Breakable.vue",
			"components/responseBuilder/PlaybookNode.vue",
			"components/responseBuilder/RunTimeline.vue",
			"components/responseBuilder/untrustedText.ts",
			"components/responseBuilder/resultShape.ts",
			"components/responseBuilder/resultExport.ts",
			"components/responseBuilder/JsonTree.vue",
			"components/responseBuilder/ResultTable.vue",
			"components/responseBuilder/ResultViewer.vue",
			"views/responseBuilder/ResponseBuilder.vue",
			"views/responseBuilder/summaryPost.ts",
			// D04: the Apps & Actions browser
			"components/responseBuilder/catalog.ts",
			"components/responseBuilder/useCatalog.ts",
			"components/responseBuilder/prefs.ts",
			"components/responseBuilder/AppsBrowser.vue",
			"components/responseBuilder/CatalogRow.vue",
			"components/responseBuilder/useBlockPlacement.ts",
			"components/responseBuilder/usePaneWidth.ts",
			// D05: the action documentation and the Apps page
			"components/responseBuilder/ActionDoc.vue",
			"components/responseBuilder/AppsPage.vue",
			"components/responseBuilder/PaneResizeHandle.vue",
			"components/responseBuilder/actionDoc.ts",
			"components/responseBuilder/appsRoute.ts",
			// D16: the two-level datapath picker and its pure engine-port
			"components/responseBuilder/DatapathPicker.vue",
			"components/responseBuilder/resolvePath.ts",
			// D18: playbook identity, the library drawer and the settings drawer
			"components/responseBuilder/playbookIdentity.ts",
			"components/responseBuilder/LibraryPanel.vue",
			"components/responseBuilder/PlaybookSettings.vue"
		]) {
			expect(paths, name).toContain(name)
			expect(FILES.find(([p]) => p === name)?.[1].trim().length, name).toBeGreaterThan(0)
		}
		expect(TOKENS.has("--rb-surface")).toBe(true)
		expect(TOKENS.has("--rb-fg")).toBe(true)
	})
})

describe("no-truncation guard: builder files", () => {
	it.each(FILES.map(([p, t]) => [p, t] as const))("%s cuts nothing", (path, text) => {
		expect(scan(path, text, TOKENS)).toEqual([])
	})
})

describe("no-truncation guard: self-test", () => {
	const flags = (text: string, path = "components/responseBuilder/X.vue") => scan(path, text, TOKENS)

	it("flags a planted ellipsis", () => {
		expect(flags("a { text-overflow: ellipsis; }")).toHaveLength(1)
		expect(flags("<n-ellipsis>x</n-ellipsis>").length).toBeGreaterThan(0)
		expect(flags("<span>Loading…</span>").length).toBeGreaterThan(0)
		expect(flags("const t = \"Loading…\"").length).toBeGreaterThan(0)
		// a template text node that ends a line, as the formatter writes long content
		expect(flags("<span>\n\tLoading…\n</span>").length).toBeGreaterThan(0)
		expect(flags("<span>\n\tLoading...\n</span>").length).toBeGreaterThan(0)
		expect(flags("const a = [\n\t...rest\n]", "components/responseBuilder/x.ts")).toEqual([])
		expect(flags("return \"{…}\"").length).toBeGreaterThan(0)
	})

	it("flags each rule without its marker and accepts it with one", () => {
		const pairs: [string, string][] = [
			["x.slice(0, 8)", "x.slice(0, 8) // rb-allow-slice: id"],
			["x.substring(0, 3)", "x.substring(0, 3) // rb-allow-slice: prefix"],
			["overflow: hidden;", "overflow: hidden; /* rb-clip: decorative */"],
			["overflow-x: clip;", "overflow-x: clip; /* rb-clip: decorative */"],
			["white-space: nowrap;", "white-space: nowrap; /* rb-nowrap: a key cap */"],
			["max-height: 200px;", "max-height: 200px; /* rb-clamp: show-more */"],
			["max-height: 200px;", "max-height: 200px; /* rb-cap: scrolls inside */"],
			// the same rules in JS style objects
			["style: { overflow: \"hidden\" }", "style: { overflow: \"hidden\" } // rb-clip: decorative"],
			["style: { overflowX: \"hidden\" }", "style: { overflowX: \"hidden\" } // rb-clip: decorative"]
		]
		for (const [bad, good] of pairs) {
			expect(flags(bad), bad).toHaveLength(1)
			expect(flags(good), good).toEqual([])
		}
	})

	it("flags line-clamp even with a marker: the browser draws its own ellipsis", () => {
		for (const src of [
			"-webkit-line-clamp: 2;",
			"-webkit-line-clamp: 2; /* rb-clamp: show-more */",
			"style: { WebkitLineClamp: 2 }",
			"style: { WebkitLineClamp: 2 } // rb-clamp: show-more"
		]) {
			expect(flags(src).length, src).toBeGreaterThan(0)
		}
	})

	it("flags banned and undeclared variables", () => {
		expect(flags("color: var(--bg-color);").length).toBeGreaterThan(0)
		expect(flags("color: var(--text-color-base);").length).toBeGreaterThan(0)
		expect(flags("color: var(--rb-fg2);")).toEqual(["components/responseBuilder/X.vue:1: undeclared variable --rb-fg2"])
		expect(flags("color: var(--rb-fg); background: var(--bg-default-color); border-color: var(--vf-node-color);")).toEqual([])
		expect(flags(".a { --local: red; color: var(--local); }")).toEqual([])
	})

	it("flags small fonts, broken icons, raw HTML and truncating classes", () => {
		expect(flags("font-size: 10px;")).toHaveLength(1)
		expect(flags("font-size: 10.5px;")).toHaveLength(1)
		expect(flags("labelStyle: { fontSize: \"9px\" }")).toHaveLength(1)
		expect(flags("labelStyle: { fontSize: 10 }")).toHaveLength(1)
		expect(flags("labelStyle: { fontSize: 10, fontWeight: 600 }")).toHaveLength(1)
		expect(flags("labelStyle: { fontSize: \"11px\" }")).toEqual([])
		expect(flags("labelStyle: { fontSize: 12 }")).toEqual([])
		expect(flags("labelStyle: { textOverflow: \"ellipsis\" }")).toHaveLength(1)
		expect(flags("font-size: 11px;")).toEqual([])
		expect(flags("const i = 'carbon:bug'")).toHaveLength(1)
		expect(flags("const i = 'carbon:bug'", "components/responseBuilder/icons.ts")).toEqual([])
		expect(flags("const i = 'carbon:debug'")).toEqual([])
		expect(flags("<div v-html=\"x\" />")).toHaveLength(1)
		expect(flags("<span class=\"a truncate\">x</span>")).toHaveLength(1)
	})
})

// Acceptance 1 (opaque cards, chips, palette items and library rows in both themes) is checked on the
// rendered page by the main loop's light and dark screenshots; this pins the source half of it: each
// of those elements declares an opaque surface token, which tokens.scss defines for both themes: the
// surface itself, or one of the Console look's three planes (body, pane, raise) it is drawn on.
describe("no-truncation guard: opaque surfaces", () => {
	function ownDeclarations(text: string, selector: string): string {
		const esc = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
		return new RegExp(`${esc}(?![\\w-])\\s*\\{([^{}]*)`).exec(text)?.[1] ?? ""
	}
	const file = (name: string) => FILES.find(([p]) => p === name)?.[1] ?? ""

	it.each([
		["components/responseBuilder/PlaybookNode.vue", ".pb-node"],
		["components/responseBuilder/CatalogRow.vue", ".rb-cat-row"],
		["components/responseBuilder/CatalogRow.vue", ".rb-cat-app"],
		["components/responseBuilder/RunInputsPanel.vue", ".rb-chip"],
		["components/responseBuilder/LibraryPanel.vue", ".rb-lib-item"],
		["components/responseBuilder/ActionDoc.vue", ".rb-doc"],
		["components/responseBuilder/AppsPage.vue", ".rb-ap-card"]
	])("%s %s sets an opaque background: var(--rb-surface) or a plane", (path, selector) => {
		expect(ownDeclarations(file(path), selector)).toMatch(/background\s*:\s*var\(--rb-(?:surface|body|pane|raise)\)/)
		for (const plane of ["--rb-surface", "--rb-body", "--rb-pane", "--rb-raise"]) expect(TOKENS.has(plane), plane).toBe(true)
	})
})

// RB-32: every builder select shows its chosen value whole in the trigger. WIDE_SELECT carries the wrap class, and
// every <n-select> in a builder .vue spreads it (or carries the class itself).
describe("no-truncation guard: select triggers (RB-32)", () => {
	const SELECT_TAG = /<n-select\b(?:=>|[^>])*>/g
	const bareSelects = (text: string) => [...text.matchAll(SELECT_TAG)].map(m => m[0]).filter(t => !t.includes("v-bind=\"WIDE_SELECT\"") && !t.includes("rb-wrap-trigger"))

	it("wIDE_SELECT carries rb-wrap-trigger", () => {
		expect(WIDE_SELECT.class).toBe("rb-wrap-trigger")
	})

	it.each(FILES.filter(([p]) => p.endsWith(".vue")).map(([p, t]) => [p, t] as const))("%s: every select wraps its chosen value", (_path, text) => {
		expect(bareSelects(text)).toEqual([])
	})

	it("flags a planted select that neither spreads WIDE_SELECT nor wraps", () => {
		expect(bareSelects("<n-select :options=\"o\" size=\"small\" />")).toHaveLength(1)
		expect(bareSelects("<n-select :render-label=\"o => h('b', o.label)\" v-bind=\"WIDE_SELECT\" />")).toEqual([])
		expect(bareSelects("<n-select class=\"rb-wrap-trigger\" />")).toEqual([])
	})
})

// RB-32 review: naive-ui's dropdown keeps an entry's label on one line at a fixed height, so a long one (a folded
// "Approvals, 3 waiting for your decision, …") ran past the window. Every builder dropdown carries rb-wrap-menu, whose
// rules in tokens.scss wrap the label and cap the menu at the window's width.
describe("no-truncation guard: dropdown menus (RB-32)", () => {
	const DROPDOWN_TAG = /<n-dropdown\b(?:=>|[^>])*>/g
	const bareDropdowns = (text: string) => [...text.matchAll(DROPDOWN_TAG)].map(m => m[0]).filter(t => !t.includes("rb-wrap-menu"))
	const tokens = FILES.find(([p]) => p.endsWith("responseBuilder/tokens.scss"))?.[1] ?? ""

	it("tokens.scss wraps a dropdown entry's label and caps the menu at the window", () => {
		expect(tokens).toMatch(/\.rb-wrap-menu\.n-dropdown-menu \{\s*max-width: min\(360px, calc\(100vw - 32px\)\);/)
		expect(tokens).toMatch(/\.rb-wrap-menu\.n-dropdown-menu \.n-dropdown-option \.n-dropdown-option-body \{\s*height: auto;/)
		expect(tokens).toMatch(
			/\.rb-wrap-menu\.n-dropdown-menu \.n-dropdown-option \.n-dropdown-option-body \.n-dropdown-option-body__label \{[^}]*white-space: normal;[^}]*overflow-wrap: anywhere;/
		)
	})

	it.each(FILES.filter(([p]) => p.endsWith(".vue")).map(([p, t]) => [p, t] as const))("%s: every dropdown wraps its labels", (_path, text) => {
		expect(bareDropdowns(text)).toEqual([])
	})

	it("flags a planted dropdown without rb-wrap-menu", () => {
		expect(bareDropdowns("<n-dropdown trigger=\"click\" :options=\"o\">")).toHaveLength(1)
		expect(bareDropdowns("<n-dropdown trigger=\"click\" class=\"rb-scope rb-wrap-menu\" :options=\"o\">")).toEqual([])
	})
})
