/**
 * TerminalNode in the Console look: Start and End are pills. The pill says what a glance needs (Start: the alert it
 * runs on, a mark when run inputs are unset, a check once a run started from it; End: the run's progress, then its
 * outcome's icon); everything else the terminal knows (Start's alert name, customer and run inputs; End's writes and
 * changes before a run, its outcome sentence after) is kept in the details that open beside the pill on hover,
 * selection or keyboard focus. Below the Detail zoom the pill grows from its port's edge by a transform, so its box never
 * changes and the line that ends on its port never moves.
 */
import type { EndView, StartView } from "../graphView"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import TerminalNode from "../TerminalNode.vue"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({
		name: "Handle",
		props: { type: String, position: String },
		setup: props => () => h("span", { "class": "handle-stub", "data-type": props.type, "data-position": props.position })
	}),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { "class": "icon-stub", "data-icon": p.name }) })
}))

const START: StartView = {
	kind: "start",
	alertId: 5,
	alertName: "Suspicious PowerShell on acme-dc-01",
	customer: "acme",
	rows: [{ key: "host", label: "Host", value: "acme-laptop-07" }],
	unsetCount: 2
}
const text = (s: string) => s.replace(/\s+/g, " ").trim()
/**
 * The pill's words: its parts are flex items split by a CSS gap, with no space between them in the DOM, so each text
 * node is read on its own and joined with one.
 */
function words(el: Element): string {
	const out: string[] = []
	const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
	while (walker.nextNode()) {
		const t = text(walker.currentNode.textContent ?? "")
		if (t) out.push(t)
	}
	return out.join(" ")
}

function start(view: StartView | null, extra: Record<string, unknown> = {}, provide: unknown = null) {
	return mount(TerminalNode, {
		props: { id: "__start__", data: { kind: "start" }, view, ...extra },
		global: provide ? { provide: { [BuilderKey as symbol]: provide } } : {}
	})
}
function end(view: EndView, extra: Record<string, unknown> = {}) {
	return mount(TerminalNode, { props: { id: "__end__", data: { kind: "end" }, view, ...extra } })
}

describe("the Start pill", () => {
	it("names the alert it runs on, and marks unset run inputs with an icon that says how many", () => {
		const w = start(START)
		const pill = w.find("[data-test=tn-pill]")
		expect(words(pill.element)).toBe("Start · alert #5")
		expect(pill.find(".tn-tile .icon-stub").attributes("data-icon")).toBe("carbon:play-filled-alt")
		const mark = pill.find(".tn-mark.tone-warning")
		expect(mark.attributes("aria-label")).toBe("2 inputs not set")
		expect(mark.attributes("title")).toBe("2 inputs not set")
	})

	it("says 'no alert' without one, and has no mark when every input is set", () => {
		const w = start({ ...START, alertId: null, alertName: "", unsetCount: 0 })
		expect(words(w.find("[data-test=tn-pill]").element)).toBe("Start · no alert")
		expect(w.find(".tn-mark").exists()).toBe(false)
	})

	it("keeps the alert's name, the customer, each set run input and the unset count in its details", () => {
		const d = start(START).find("[data-test=tn-details]")
		expect(text(d.find(".tn-alert").text())).toBe("#5 Suspicious PowerShell on acme-dc-01")
		expect(d.find(".tn-cust").text()).toBe("acme")
		expect(d.findAll(".tn-row").map(r => [text(r.find(".tn-row-k").text()), text(r.find(".tn-row-v").text())])).toEqual([["Host", "acme-laptop-07"]])
		expect(text(d.find(".tn-unset").text())).toBe("2 inputs not set")
		// an alert's name is the SOC's data: a hidden character in it is shown as a marker, never drawn
		const hidden = start({ ...START, alertName: "a\u202Eb" })
		expect(hidden.find(".tn-alert").text()).toContain("⟨U+202E⟩")
		expect(hidden.html()).not.toContain("\u202E")
	})

	it("carries a check once a run on the canvas started from it (Run only)", () => {
		const ctx = (readOnly: boolean, rows: number) => ({ canvasReadOnly: ref(readOnly), runNodes: ref(Array.from({ length: rows }, (_, i) => ({ node_id: `r${i}` }))) })
		const ran = start(START, {}, ctx(true, 2)).find(".tn-mark.tone-success")
		expect(ran.exists()).toBe(true)
		expect(ran.attributes("aria-label")).toBe("The run started here")
		expect(ran.find(".icon-stub").attributes("data-icon")).toBe("carbon:checkmark-filled")
		expect(start(START, {}, ctx(false, 2)).find(".tn-mark.tone-success").exists()).toBe(false)
		expect(start(START, {}, ctx(true, 0)).find(".tn-mark.tone-success").exists()).toBe(false)
		expect(start(START).find(".tn-mark.tone-success").exists()).toBe(false)
	})

	it("has the source handle facing the next rank and a '+' that asks for a block after it", async () => {
		const w = start(START)
		expect(w.find(".handle-stub").attributes("data-type")).toBe("source")
		expect(w.find(".handle-stub").attributes("data-position")).toBe("bottom")
		expect(start(START, { direction: "LR" }).find(".handle-stub").attributes("data-position")).toBe("right")
		await w.get(".tn-add").trigger("click")
		expect(w.emitted("add-after")?.[0]?.[0]).toMatchObject({ id: "__start__" })
	})
})

describe("the End pill", () => {
	it("before a run is the name alone; the writes and changes are in its details", () => {
		const view: EndView = { kind: "end", phase: "pre", chips: [{ key: "write", icon: "carbon:edit", text: "1 writes to CoPilot", tone: "primary" }], progress: null, outcome: null }
		const w = end(view)
		expect(words(w.find("[data-test=tn-pill]").element)).toBe("End")
		expect(w.find("[data-test=tn-pill] .tn-tile .icon-stub").attributes("data-icon")).toBe("carbon:flag")
		expect(w.find(".tn-node").classes()).not.toContain("tn-idle")
		expect(w.find("[data-test=tn-details] .tn-chip").text()).toBe("1 writes to CoPilot")
		expect(w.find(".handle-stub").attributes("data-type")).toBe("target")
		expect(w.find(".tn-add").exists()).toBe(false)
	})

	it("while the run is under way shows how far it got, stepped back", () => {
		const w = end({ kind: "end", phase: "running", chips: [], progress: { done: 3, total: 11 }, outcome: null })
		expect(words(w.find("[data-test=tn-pill]").element)).toBe("End 3 / 11")
		expect(w.find(".tn-node").classes()).toContain("tn-idle")
		expect(text(w.find("[data-test=tn-details]").text())).toBe("Running — 3 / 11")
	})

	it("after the run carries the outcome's icon in its tone, the sentence in its title and its details", () => {
		const outcome = { icon: "carbon:checkmark-filled", tone: "success" as const, text: "Run completed — 2 of 2 succeeded" }
		const w = end({ kind: "end", phase: "outcome", chips: [], progress: null, outcome })
		const mark = w.find("[data-test=tn-pill] .tn-mark")
		expect(mark.classes()).toContain("tone-success")
		expect(mark.attributes("aria-label")).toBe("Run completed — 2 of 2 succeeded")
		expect(mark.find(".icon-stub").attributes("data-icon")).toBe("carbon:checkmark-filled")
		expect(w.find(".tn-outcome").text()).toBe("Run completed — 2 of 2 succeeded")
		expect(w.find(".tn-node").classes()).not.toContain("tn-idle")
	})
})

describe("the pill by zoom", () => {
	it("hands the canvas scale to its CSS: 1 at the Detail level, 1 / zoom below it, at most 2", () => {
		const scaleAt = (zoom: number) => (start(START, { zoom }).find(".tn-node").element as HTMLElement).style.getPropertyValue("--rb-cz")
		expect(scaleAt(1)).toBe("1")
		expect(scaleAt(0.9)).toBe("1")
		expect(scaleAt(0.8)).toBe("1.25")
		expect(scaleAt(0.45)).toBe("2")
		expect(start(START, { zoom: 0.45 }).find(".tn-node").attributes("data-level")).toBe("overview")
		expect(start(START).find(".tn-node").attributes("data-level")).toBe("detail")
	})

	it("grows by a transform from the edge its port sits on, so its box and its port never move", () => {
		const src = readFileSync(join(__dirname, "..", "TerminalNode.vue"), "utf8")
		const pill = src.match(/\n\.tn-pill \{[^}]*\}/)?.[0] ?? ""
		expect(pill).toContain("transform: scale(var(--rb-cz, 1));")
		// Start's port is under it (right of it, left to right), End's above it (left of it)
		expect(pill).toContain("transform-origin: center bottom;")
		expect(src).toMatch(/\.tn-node\.tn-end \.tn-pill \{\s*transform-origin: center top;/)
		expect(src).toMatch(/\.tn-node\.dir-lr \.tn-pill \{\s*transform-origin: right center;/)
		expect(src).toMatch(/\.tn-node\.tn-end\.dir-lr \.tn-pill \{\s*transform-origin: left center;/)
		// the port's own box is a point at every zoom (Vue Flow never measures it again); the ring on it grows
		const port = src.match(/\n\.tn-handle \{[\s\S]*?\n\}/)?.[0] ?? ""
		expect(port.split("&::after")[0]).toMatch(/width: 1px;\s*min-width: 0;\s*height: 1px;\s*min-height: 0;/)
		expect(port.split("&::after")[0]).not.toContain("--rb-cz")
		expect(port.split("&::after")[1]).toContain("width: calc(9px * var(--rb-cz, 1));")
		// the Overview hides the ports without removing them: the connections still start and end on them
		expect(src).toMatch(/\.tn-node\[data-level="overview"\] \.tn-handle \{\s*opacity: 0;/)
		// the details open on hover and selection here (keyboard focus: the canvas rules), and nothing is cut
		expect(src).toMatch(/\.tn-node:hover \.tn-details,\s*\.tn-node\.selected \.tn-details \{\s*display: flex;/)
		expect(src).not.toMatch(/ellipsis|line-clamp/)
	})
})
