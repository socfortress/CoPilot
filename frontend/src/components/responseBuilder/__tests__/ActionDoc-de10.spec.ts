/**
 * DE-10 and the Console board A7: the action documentation's order and its narrow widths. An action that changes
 * something says so first; then what it does, what it needs, what it gives back, and its facts (an action that only
 * reads says so there). A table's caption is read out, not shown (its heading says it). In the 560px container a line
 * that would only say "—" is left out, the facts keep two columns down to 300px (the Apps page shows them so in its 340px column), and a parameter row reads its heading,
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

describe("actionDoc order (DE-10, board A7)", () => {
	/** The documentation's parts, by name, in the order they are in the page. */
	function order(w: ReturnType<typeof render>): string[] {
		return w
			.findAll(".rb-doc-body > *")
			.map(el => {
				if (el.classes().includes("rb-doc-callout")) return "risk"
				if (el.element.tagName === "DL") return "facts"
				return el.find("h3").exists() ? el.find("h3").text().replace(/\s*·.*$/s, "") : ""
			})
			.filter(Boolean)
	}

	it("an action that only reads: what it does, needs and gives back, then its facts and its risk line", () => {
		const w = render("velociraptor:collect:Windows.System.Pslist")
		expect(order(w)).toEqual(["Description", "Needs", "Parameters", "Gives back", "facts", "risk", "Data safety"])
		expect(w.findAll("dl.rb-doc-facts dt").length).toBeGreaterThan(0)
		// what it does is in a word under its name all the same
		expect(w.get(".rb-doc-riskword").text()).toBe("Read-only")
		w.unmount()
	})

	it("an action that changes something says so before anything else, once", () => {
		const w = render("copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION")
		const parts = order(w)
		expect(parts.slice(0, 2)).toEqual(["risk", "Description"])
		expect(parts.filter(p => p === "risk")).toHaveLength(1)
		w.unmount()
	})
})

describe("actionDoc at narrow widths (DE-10)", () => {
	const narrow = containerBlock(560)
	const narrowest = containerBlock(300)

	it("a table's caption is read out, not shown, at every width", () => {
		const w = render("velociraptor:collect:Windows.System.Pslist")
		expect(w.findAll("table.rb-doc-table caption").every(c => c.text().length > 0)).toBe(true)
		w.unmount()
		expect(rule(STYLE, ".rb-doc-section h3.rb-doc-sr")).toMatch(/clip-path:\s*inset\(50%\)/)
		expect(STYLE).toMatch(/\.rb-doc-caption,\s*\.rb-doc-section h3\.rb-doc-sr \{/)
		expect(narrow).not.toContain("rb-doc-caption")
	})

	it("a cell that only holds a dash is left out of the narrow lines, and only that one", () => {
		const w = render("node:virustotal_ioc")
		const cells = w.findAll("tr.rb-doc-input td:last-child, tr.rb-doc-output td:nth-child(n + 3)")
		expect(cells.length).toBeGreaterThan(0)
		for (const c of cells) {
			const label = c.find(".rb-doc-cell-label").text()
			const empty = c.text().slice(label.length).trim() === "—"
			expect(c.classes().includes("rb-doc-cell-none"), c.text()).toBe(empty)
		}
		w.unmount()
		expect(rule(narrow, ".rb-doc-table tr td.rb-doc-cell-none")).toMatch(/display:\s*none/)
	})

	it("the facts keep two columns in the 560px container and stack only under 300px", () => {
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
