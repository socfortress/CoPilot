/**
 * PlaybookEdge (CF-7): an "on failure" edge is drawn dotted in the error hue with an "On failure" pill, and the run
 * on the canvas says in words how it took each edge: a failure edge taken, not taken, or "may have run — neither
 * path ran"; a plain edge out of a block with a failure path says when the failure path ran instead. The True /
 * False pills are unchanged. Text only: never colour alone, never cut.
 */
import type { EdgeRunState } from "../failurePaths"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import PlaybookEdge from "../PlaybookEdge.vue"

vi.mock("@vue-flow/core", () => ({
	BaseEdge: defineComponent({
		name: "BaseEdge",
		props: { id: String, path: String, markerEnd: String, style: Object },
		setup: props => () => h("path", { class: "base-edge", "data-style": JSON.stringify(props.style ?? {}) })
	}),
	EdgeLabelRenderer: defineComponent({ name: "EdgeLabelRenderer", setup: (_p, { slots }) => () => h("div", { class: "elr" }, slots.default?.()) }),
	getSmoothStepPath: () => ["M0 0", 10, 20],
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { "data-icon": p.name }) })
}))

function edge(branch: string | undefined, runState: EdgeRunState | null = null) {
	return mount(PlaybookEdge, {
		props: { id: "e1", source: "a", target: "b", sourceX: 0, sourceY: 0, targetX: 10, targetY: 40, data: branch ? { branch } : {}, runState }
	})
}
const styleOf = (w: ReturnType<typeof edge>): Record<string, string> => JSON.parse(w.find(".base-edge").attributes("data-style") ?? "{}")
const pill = (w: ReturnType<typeof edge>) => w.find(".pe-pill")

describe("playbookEdge: the failure edge (CF-7)", () => {
	it("draws a failure edge dotted in the error hue with an 'On failure' pill", () => {
		const w = edge("failure")
		expect(styleOf(w)).toMatchObject({ stroke: "var(--rb-branch-failure)", strokeDasharray: "2 4" })
		expect(pill(w).text()).toBe("On failure")
		expect(pill(w).classes()).toContain("pe-failure")
	})

	it("says how a run took the failure edge, in words", () => {
		const taken = edge("failure", "taken")
		expect(pill(taken).text()).toBe("On failure · taken")
		expect(pill(taken).classes()).toContain("is-taken")
		expect(styleOf(taken).strokeWidth).toBe("3")
		expect(pill(edge("failure", "not-taken")).text()).toBe("On failure · not taken")
		expect(styleOf(edge("failure", "not-taken")).opacity).toBe("0.35")
		expect(pill(edge("failure", "unknown")).text()).toBe("On failure · may have run — neither path ran")
	})

	it("a plain edge says only what a failure did to it", () => {
		expect(pill(edge(undefined)).exists()).toBe(false)
		expect(pill(edge(undefined, "not-taken")).text()).toBe("Not taken: the failure path ran")
		expect(pill(edge(undefined, "unknown")).text()).toBe("May have run — neither path ran")
		expect(pill(edge(undefined, "not-taken")).classes()).toContain("pe-plain")
		expect(styleOf(edge(undefined))).toEqual({ stroke: "var(--rb-fg-3)", strokeWidth: "1.75" })
	})

	it("leaves the True / False pills and strokes as they were", () => {
		expect(pill(edge("true")).text()).toBe("True")
		expect(styleOf(edge("true"))).toEqual({ stroke: "var(--rb-branch-true)", strokeWidth: "1.75" })
		expect(pill(edge("false")).text()).toBe("False")
		expect(styleOf(edge("false"))).toEqual({ stroke: "var(--rb-branch-false)", strokeWidth: "1.75", strokeDasharray: "6 3" })
		// an unknown label is drawn neutral, with no pill
		expect(pill(edge("maybe")).exists()).toBe(false)
		expect(styleOf(edge("maybe")).stroke).toBe("var(--rb-fg-3)")
	})
})

// --- DE-4: the run's path on the edges ------------------------------------------------------------------------------
const TAKEN_STROKE = "color-mix(in srgb, var(--success-color) 70%, var(--rb-fg-3))"
const pills = (w: ReturnType<typeof edge>) => w.findAll(".pe-pill").map(p => p.text())
const line = (w: ReturnType<typeof edge>) => w.find(".pe-line")

describe("playbookEdge: the run's path (DE-4)", () => {
	it("an edge the run went through is solid in the success tint, 2px (2.5 selected), whatever its branch", () => {
		for (const br of [undefined, "true", "false"]) {
			const st = styleOf(edge(br, "taken"))
			expect(st.stroke).toBe(TAKEN_STROKE)
			expect(st.strokeWidth).toBe("2")
			expect(st.strokeDasharray).toBeUndefined()
			expect(st.opacity).toBeUndefined()
		}
		const selected = mount(PlaybookEdge, {
			props: { id: "e1", source: "a", target: "b", sourceX: 0, sourceY: 0, targetX: 10, targetY: 40, data: {}, selected: true, runState: "taken" }
		})
		expect(styleOf(selected).strokeWidth).toBe("2.5")
		expect(line(edge(undefined, "taken")).classes()).toContain("is-taken")
	})

	it("a True / False branch the run didn't go through fades to 35% and says 'Not taken' beside its branch pill", () => {
		for (const rs of ["not-taken", "closed"] as const) {
			const t = edge("true", rs)
			expect(styleOf(t).opacity).toBe("0.35")
			expect(pills(t)).toEqual(["True", "Not taken"])
			expect(pills(edge("false", rs))).toEqual(["False", "Not taken"])
			expect(line(t).classes()).toContain("is-faded")
		}
		// a branch that was taken has only its branch pill
		expect(pills(edge("true", "taken"))).toEqual(["True"])
	})

	it("a plain edge the run never went through says 'Not taken' once; a failure edge merges it into its own pill", () => {
		const plain = edge(undefined, "closed")
		expect(pills(plain)).toEqual(["Not taken"])
		expect(plain.find(".pe-pill").classes()).toContain("pe-plain")
		expect(styleOf(plain).opacity).toBe("0.35")
		const failure = edge("failure", "closed")
		expect(pills(failure)).toEqual(["On failure · not taken"])
		expect(styleOf(failure).opacity).toBe("0.35")
	})

	it("an edge its source took into a block skipped anyway fades and says 'Next block skipped', never 'Not taken'", () => {
		const t = edge("true", "held")
		expect(pills(t)).toEqual(["True", "Next block skipped"])
		expect(styleOf(t).opacity).toBe("0.35")
		expect(line(t).classes()).toContain("is-faded")
		expect(pills(edge(undefined, "held"))).toEqual(["Next block skipped"])
		expect(pills(edge("false", "held"))).toEqual(["False", "Next block skipped"])
	})

	it("an edge into a block running now moves (a dash animated by .pe-line.is-active)", () => {
		const active = edge(undefined, "active")
		expect(line(active).classes()).toContain("is-active")
		expect(line(active).find(".base-edge").exists()).toBe(true)
		expect(styleOf(active)).toMatchObject({ stroke: TAKEN_STROKE, strokeDasharray: "6 4" })
		const failure = edge("failure", "active")
		expect(pills(failure)).toEqual(["On failure · taken"])
		expect(styleOf(failure)).toMatchObject({ stroke: "var(--rb-branch-failure)", strokeWidth: "3", strokeDasharray: "6 4" })
	})

	it("a failure path taken keeps its error hue, 3px, and goes solid (never a success tint)", () => {
		const st = styleOf(edge("failure", "taken"))
		expect(st).toEqual({ stroke: "var(--rb-branch-failure)", strokeWidth: "3" })
	})

	it("an idle edge has no run class", () => {
		expect(line(edge("true")).classes()).toEqual(["pe-line"])
		expect(pills(edge("true"))).toEqual(["True"])
	})

	it("honours reduced motion and never truncates (the component's own source)", () => {
		const src = readFileSync(join(__dirname, "..", "PlaybookEdge.vue"), "utf-8")
		const reduced = /@media \(prefers-reduced-motion: reduce\) \{([\s\S]*?)\n\}/.exec(src)?.[1] ?? ""
		expect(reduced).toMatch(/\.pe-line\.is-active :deep\(\.vue-flow__edge-path\) \{\s*animation: none;/)
		expect(src).toMatch(/@keyframes pe-flow/)
		expect(src).not.toMatch(/ellipsis|line-clamp/)
	})
})

// DE-P1: the edge's two buttons carry their own accessible names, on hover as when selected.
describe("playbookEdge controls (DE-P1)", () => {
	it("names the delete and insert buttons once the edge is hovered", async () => {
		const w = edge(undefined)
		expect(w.find('[aria-label="Delete this connection"]').exists()).toBe(false)
		await w.find(".pe-mid").trigger("mouseenter")
		expect(w.find('button[aria-label="Delete this connection"]').exists()).toBe(true)
		expect(w.find('button[aria-label="Insert a block here"]').exists()).toBe(true)
	})

	it("shows both named buttons on a selected edge", () => {
		const w = mount(PlaybookEdge, { props: { id: "e1", source: "a", target: "b", sourceX: 0, sourceY: 0, targetX: 10, targetY: 40, data: {}, selected: true } })
		expect(w.findAll("button.pe-btn").map(b => b.attributes("aria-label"))).toEqual(["Delete this connection", "Insert a block here"])
	})
})
