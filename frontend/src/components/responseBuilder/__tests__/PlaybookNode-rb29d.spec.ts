/**
 * RB-29D: the block card says when its stored result was cut to its size limit (one line: the server's note and the
 * limit, whole, as text; hidden in the overview), and a summary the backend cut, ending with its fixed note, reads whole
 * once Show more is opened.
 */
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import PlaybookNode from "../PlaybookNode.vue"
import { RESULT_CUT_NOTE } from "../resultShape"
import { BACKEND_RESULT_CUT_NOTE, BACKEND_TEXT_CUT_NOTE } from "./fixtures/backendTexts"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))
vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({ name: "Handle", props: { type: String, position: String, id: String, style: [String, Object] }, setup: () => () => h("span") }),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))

const SEARCH: PlaybookNodeType = {
	type: "event_search",
	label: "Event search",
	category: "enrichment",
	description: "Search events",
	icon: "carbon:search",
	inputs: [{ name: "query", label: "Query", kind: "literal", required: true }],
	required_scopes: [],
	output_kind: "result",
	risk: "read"
}

function card(result: PlaybookNodeRun, zoom = 1) {
	return mount(PlaybookNode, { props: { id: "n1", data: { def: SEARCH, bindings: { query: "x" }, result }, zoom } })
}

const MB2 = 2 * 1024 * 1024

describe("playbookNode: a result cut to its size limit (RB-29D)", () => {
	const cut: PlaybookNodeRun = {
		node_id: "n1",
		node_type: "event_search",
		status: "ok",
		summary: "Found 412 events",
		data: { events: [], truncated: { field: "events", kept: 0, total: 412 }, result_cut: { note: BACKEND_RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 3 } }
	}

	it("says so in one line with the note and the limit", () => {
		const w = card(cut)
		const line = w.find("[data-test=pb-result-cut]")
		expect(line.exists()).toBe(true)
		expect(line.attributes("role")).toBe("note")
		expect(line.text()).toBe(`${RESULT_CUT_NOTE} (2 MB limit).`)
		expect(w.html()).not.toMatch(/line-clamp|text-overflow|…/)
	})

	it("is hidden in the overview, and absent for a result that wasn't cut", () => {
		expect(card(cut, 0.3).find("[data-test=pb-result-cut]").exists()).toBe(false)
		expect(card({ ...cut, data: { events: [] } }).find("[data-test=pb-result-cut]").exists()).toBe(false)
	})

	it("a summary the backend cut reads whole, its fixed note included, once Show more is opened", async () => {
		const summary = `${"word ".repeat(797)}w${BACKEND_TEXT_CUT_NOTE}`
		const w = card({ ...cut, summary })
		const more = w.findAll("button").find(b => b.text() === "Show more")
		expect(more, "the long summary offers Show more").toBeDefined()
		await more?.trigger("click")
		const lit = w.find(".pb-result .pb-lit")
		expect(lit.classes()).not.toContain("pb-collapsed")
		expect(lit.text().endsWith("[cut to its size limit]")).toBe(true)
		expect(lit.text().replace(/\s+/g, " ")).toBe(summary.replace(/\s+/g, " ").trim())
	})

	it("a note with a hidden character gets its marker and the card's warning line", () => {
		const w = card({ ...cut, data: { result_cut: { note: "Cut\u200B here", limit_bytes: MB2 } } })
		expect(w.find("[data-test=pb-result-cut]").text()).toContain("⟨U+200B⟩")
		expect(w.find(".pb-hidden-warn").exists()).toBe(true)
	})
})

describe("playbookNode: a for-each result cut to its size limit (RB-29D)", () => {
	const KB64 = 64 * 1024
	const cutItem = (i: number) => ({ row: i, result_cut: { note: BACKEND_RESULT_CUT_NOTE, limit_bytes: KB64, shortened: 1 } })

	it("says the list cut and the items each cut to their own limit, in one line", () => {
		const data = {
			count: 200,
			ok: 200,
			failed: 0,
			items: [cutItem(0), { row: 1 }, cutItem(2)],
			results: [{ status: "ok" }, { status: "ok" }, { status: "ok" }],
			result_cut: { note: BACKEND_RESULT_CUT_NOTE, limit_bytes: MB2, shortened: 1, field: "items", kept: 3, of: 200 }
		}
		const w = card({ node_id: "n1", node_type: "event_search", status: "ok", summary: "Ran 200 items", data })
		const line = w.find("[data-test=pb-result-cut]")
		expect(line.text()).toBe(`${RESULT_CUT_NOTE} (2 MB limit). 2 of 3 items were each cut to their 64 KB size limit.`)
		expect(w.html()).not.toMatch(/line-clamp|text-overflow|…/)
	})

	it("items each cut, with no cut of the whole result, still get the line", () => {
		const data = { count: 2, ok: 2, failed: 0, items: [cutItem(0), cutItem(1)], results: [{ status: "ok" }, { status: "ok" }] }
		const w = card({ node_id: "n1", node_type: "event_search", status: "ok", summary: "Ran 2 items", data })
		expect(w.find("[data-test=pb-result-cut]").text()).toBe("2 of 2 items were each cut to their 64 KB size limit.")
	})
})
