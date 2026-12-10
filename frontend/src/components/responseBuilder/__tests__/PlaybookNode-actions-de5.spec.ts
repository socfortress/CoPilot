/**
 * DE-5: a block card's action button once the run reached it (SOAR_BUILDER_DESIGN.md section 3.4 item 5). Awaiting an
 * approval: "Review approval"; awaiting an answer: "Answer" (both ask the view to open the block's Configure tab);
 * anything else, a dry run's "Would run" included: "View results" (the Data pane). Never an Approve or Deny on a card,
 * and hidden in the overview (zoom below 0.6) like the card's other detail rows.
 */
import type { PlaybookNodeRun, PlaybookNodeType } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import PlaybookNode from "../PlaybookNode.vue"

vi.mock("@vue-flow/core", () => ({
	Handle: defineComponent({
		name: "Handle",
		props: { type: String, position: String, id: String, style: [String, Object] },
		setup: props => () => h("span", { class: "handle-stub", "data-type": props.type, "data-position": props.position, "data-id": props.id })
	}),
	Position: { Top: "top", Bottom: "bottom", Left: "left", Right: "right" }
}))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const ACTION: PlaybookNodeType = {
	type: "copilot_action",
	label: "CoPilot Action",
	category: "response",
	description: "Run a CoPilot Action",
	icon: "carbon:play-filled-alt",
	inputs: [{ name: "hostname", label: "Host", kind: "entity", entity_type: "host", required: true }],
	required_scopes: [],
	output_kind: "result",
	risk: "change"
}

function run(status: PlaybookNodeRun["status"], extra: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id: "n1", node_type: ACTION.type, status, summary: "", ...extra }
}

function card(result: PlaybookNodeRun | null, zoom = 1) {
	return mount(PlaybookNode, {
		props: { id: "n1", data: { def: ACTION, bindings: { hostname: { entity: "host" } }, result }, entities: { host: "ws-01" }, zoom }
	})
}

describe("the card's action button (DE-5)", () => {
	it("awaiting approval: one 'Review approval' button, a non-dragging warning button that asks for the Configure tab", async () => {
		const w = card(run("awaiting_approval"))
		expect(w.findAll(".pb-foot button")).toHaveLength(1)
		const btn = w.get("[data-test=pb-act-review]")
		expect(btn.text()).toBe("Review approval")
		expect(btn.attributes("type")).toBe("button")
		for (const c of ["pb-act", "nodrag", "nopan", "nokey", "pb-act-warning"]) expect(btn.classes()).toContain(c)
		expect(btn.find(".icon-stub").attributes("data-icon")).toBe("carbon:locked")
		await btn.trigger("click")
		expect(w.emitted("open-config")).toEqual([["n1"]])
		expect(w.emitted("view-results")).toBeUndefined()
	})

	it("awaiting an answer: 'Answer', which asks for the Configure tab", async () => {
		const w = card(run("awaiting_prompt"))
		const btn = w.get("[data-test=pb-act-answer]")
		expect(btn.text()).toBe("Answer")
		expect(btn.classes()).not.toContain("pb-act-warning")
		expect(btn.find(".icon-stub").attributes("data-icon")).toBe("carbon:help")
		await btn.trigger("click")
		expect(w.emitted("open-config")).toEqual([["n1"]])
		expect(w.emitted("view-results")).toBeUndefined()
	})

	it("a finished block: 'View results', which asks for the Data pane", async () => {
		const w = card(run("ok", { summary: "Done" }))
		const btn = w.get("[data-test=pb-act-results]")
		expect(btn.text()).toBe("View results")
		expect(btn.find(".icon-stub").attributes("data-icon")).toBe("carbon:arrow-right")
		await btn.trigger("click")
		expect(w.emitted("view-results")).toEqual([["n1"]])
		expect(w.emitted("open-config")).toBeUndefined()
	})

	it("a dry run's 'Would run' block, an error and an interrupted block read 'View results' too", () => {
		const results = [
			run("ok", { data: { dry_run: true } }),
			run("ok", { data: { dry_run: true, would_refuse: "not allowed" } }),
			run("error", { error: "boom" }),
			run("interrupted")
		]
		for (const r of results) expect(card(r).get(".pb-foot button").text()).toBe("View results")
	})

	it("no card ever carries an Approve or Deny control", () => {
		const statuses: PlaybookNodeRun["status"][] = ["awaiting_approval", "awaiting_prompt", "ok", "error", "interrupted", "denied", "pending", "running"]
		for (const s of statuses) {
			for (const b of card(run(s)).findAll("button")) expect(b.text()).not.toMatch(/^(?:Approve|Deny)/i)
		}
	})

	it("no result yet: no footer", () => {
		expect(card(null).find(".pb-foot").exists()).toBe(false)
	})

	it("hidden in the overview (zoom below 0.6), shown at normal zoom", () => {
		expect(card(run("awaiting_approval"), 0.3).find(".pb-foot").exists()).toBe(false)
		expect(card(run("awaiting_approval"), 0.59).find(".pb-foot").exists()).toBe(false)
		expect(card(run("awaiting_approval"), 1).find(".pb-foot").exists()).toBe(true)
	})

	it("sits after the result text", () => {
		const w = card(run("ok", { summary: "Commented on the alert" }))
		const result = w.get(".pb-result").element
		const foot = w.get(".pb-foot").element
		expect(result.compareDocumentPosition(foot) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
	})

	it("a double-click on the button stays on the button (it never reaches the block's own double-click)", async () => {
		const onDbl = vi.fn()
		const Host = defineComponent({
			setup: () => () =>
				h("div", { class: "host", onDblclick: onDbl }, [h(PlaybookNode, { id: "n1", data: { def: ACTION, bindings: {}, result: run("ok") } })])
		})
		const w = mount(Host)
		await w.get("[data-test=pb-act-results]").trigger("dblclick")
		expect(onDbl).not.toHaveBeenCalled()
		await w.get(".pb-node").trigger("dblclick")
		expect(onDbl).toHaveBeenCalledTimes(1)
	})

	it("a pending or running block (no outcome yet) has no footer: a run that just started adds no buttons", () => {
		expect(card(run("pending")).find(".pb-foot").exists()).toBe(false)
		expect(card(run("running")).find(".pb-foot").exists()).toBe(false)
	})

	it("its accessible name is the label, then the block it is for", () => {
		expect(card(run("awaiting_approval")).get("[data-test=pb-act-review]").attributes("aria-label")).toBe("Review approval: CoPilot Action")
		const named = mount(PlaybookNode, { props: { id: "n1", data: { def: ACTION, bindings: {}, name: "Isolate ws-01", result: run("ok") } } })
		expect(named.get("[data-test=pb-act-results]").attributes("aria-label")).toBe("View results: Isolate ws-01")
	})

	it("a double-click on '+' or 'Show more' stays on the button too: it never opens the block's Configure tab", async () => {
		const onDbl = vi.fn()
		const long = "x".repeat(400)
		const Host = defineComponent({
			setup: () => () =>
				h("div", { class: "host", onDblclick: onDbl }, [
					h(PlaybookNode, { id: "n1", data: { def: ACTION, bindings: {}, result: run("ok", { summary: long }) } })
				])
		})
		const w = mount(Host)
		await w.get(".pb-add").trigger("dblclick")
		await w.get(".pb-result .pb-more").trigger("dblclick")
		expect(onDbl).not.toHaveBeenCalled()
	})

	it("its label is whole text, never clipped", () => {
		const html = card(run("awaiting_approval")).get(".pb-foot").html()
		expect(html).not.toContain("…")
		expect(html).not.toMatch(/ellipsis|line-clamp/)
	})
})
