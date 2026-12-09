/**
 * DE-10: the action documentation at narrow widths. What the action does comes first (the risk callout, then the
 * Description), then its facts. In the 560px container a table caption is a plain line (with the table a block it
 * had shrunk to one word a line), the facts keep two columns down to 360px, and a parameter row reads its heading,
 * then "Required · Type · Default" on one wrapping line, then its description. jsdom can't evaluate container
 * queries, so the layout rules are read from the component's own styles; nothing is cut (no ellipsis, no clamp).
 */
import type { CatalogApp, CatalogEntry } from "../catalog"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import ActionDoc from "../ActionDoc.vue"
import { buildCatalog } from "../catalog"
import { fixtureSources, loaded } from "./fixtures/catalogSources"
import { nodeTypesD13 } from "./fixtures/d13"

vi.mock("../clipboard", () => ({ writeClipboard: async () => true }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const SRC = readFileSync(join(__dirname, "..", "ActionDoc.vue"), "utf-8")
const STYLE = SRC.slice(SRC.indexOf("<style"))

/** The body of the first `@container rbdoc (max-width: <px>)` block, braces balanced. */
function containerBlock(px: number): string {
	const at = STYLE.indexOf(`@container rbdoc (max-width: ${px}px)`)
	if (at < 0) return ""
	const open = STYLE.indexOf("{", at)
	let depth = 0
	for (let i = open; i < STYLE.length; i++) {
		if (STYLE[i] === "{") depth++
		else if (STYLE[i] === "}" && --depth === 0) return STYLE.slice(open + 1, i)
	}
	return ""
}

/** The declarations of `selector { … }` inside a block (first match). */
function rule(block: string, selector: string): string {
	const at = block.indexOf(`${selector} {`)
	if (at < 0) return ""
	return block.slice(block.indexOf("{", at) + 1, block.indexOf("}", at))
}

function render(key: string) {
	const model = buildCatalog(fixtureSources({ nodeTypes: loaded(nodeTypesD13()) }))
	const entry = model.byKey.get(key) as CatalogEntry
	const app = model.apps.find(a => a.id === entry.appId) as CatalogApp
	return mount(ActionDoc, { props: { entry, app }, attachTo: document.body })
}

describe("actionDoc order (DE-10)", () => {
	it("the risk callout, then the Description, then the facts", () => {
		const w = render("velociraptor:collect:Windows.System.Pslist")
		const risk = w.get(".rb-doc-callout").element
		const desc = w.findAll("section.rb-doc-section").find(s => s.find("h3").text() === "Description")?.element
		const facts = w.get("dl.rb-doc-facts").element
		expect(desc).toBeDefined()
		const follows = (a: Element, b: Element) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0
		expect(follows(risk, desc as Element)).toBe(true)
		expect(follows(desc as Element, facts)).toBe(true)
		expect(w.findAll("dl.rb-doc-facts dt").length).toBeGreaterThan(0)
		w.unmount()
	})
})

describe("actionDoc at narrow widths (DE-10)", () => {
	const narrow = containerBlock(560)
	const narrowest = containerBlock(360)

	it("the caption is a plain line, not a shrunk table caption", () => {
		expect(rule(narrow, ".rb-doc-caption")).toMatch(/display:\s*block/)
	})

	it("the facts keep two columns in the 560px container and stack only under 360px", () => {
		expect(rule(narrow, ".rb-doc-facts")).toMatch(/grid-template-columns:\s*max-content minmax\(0, 1fr\)/)
		expect(narrowest).not.toBe("")
		expect(rule(narrowest, ".rb-doc-facts")).toMatch(/grid-template-columns:\s*minmax\(0, 1fr\)/)
	})

	it("a parameter row wraps its Required, Type and Default onto one line between its heading and description", () => {
		expect(rule(narrow, ".rb-doc-table tr.rb-doc-param")).toMatch(/display:\s*flex/)
		expect(rule(narrow, ".rb-doc-table tr.rb-doc-param")).toMatch(/flex-wrap:\s*wrap/)
		expect(narrow).toMatch(/tr\.rb-doc-param td:first-child,\s*\.rb-doc-table tr\.rb-doc-param td:last-child \{\s*flex: 0 0 100%/)
		expect(narrow).toMatch(/td:nth-child\(4\)::before \{\s*content: "·"/)
	})

	it("nothing is cut", () => {
		expect(SRC).not.toMatch(/text-overflow:\s*ellipsis|line-clamp/)
	})
})

// DE-10 review: a parameter with no default reads "· Default —" on the narrow line, as if "—" were its value: left out.
describe("actionDoc: a parameter without a default (DE-10 review)", () => {
	it("marks its Default cell, and only that one, and the narrow layout hides it", () => {
		const w = render("velociraptor:collect:Windows.System.Pslist")
		const rows = w.findAll("tr.rb-doc-param")
		expect(rows.length).toBeGreaterThan(0)
		for (const r of rows) {
			const cell = r.findAll("td")[3]
			const empty = cell.text().replace(/^Default/, "").trim() === "—"
			expect(cell.classes().includes("rb-doc-param-nodefault")).toBe(empty)
		}
		expect(rule(containerBlock(560), ".rb-doc-table tr.rb-doc-param td.rb-doc-param-nodefault")).toMatch(/display:\s*none/)
		// the wide table keeps every cell
		expect(STYLE.slice(0, STYLE.indexOf("@container rbdoc"))).not.toContain("rb-doc-param-nodefault")
		w.unmount()
	})
})
