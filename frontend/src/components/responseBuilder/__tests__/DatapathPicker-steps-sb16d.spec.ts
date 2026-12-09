/**
 * SB-16D: the datapath picker's "Steps" group on a Shuffle workflow block. A listed workflow's step keys become one
 * card each (the label as text in a <bdi>, the key, app · action, the untrusted tag, the repeated-label note), with
 * "Use its result", "Its status", "Its label" and "Type a field of its result". A block with no listed workflow
 * offers only the declared step_results and a hint. A looping workflow block offers the first item's and first run
 * row's result and "Run once per item"; a block looping over a workflow block's runs gets one "Current item" row per
 * step, which binds the ItemRef to that step's result.
 */
import type { WorkflowListingLike } from "../shuffleStepResults"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DatapathPicker from "../DatapathPicker.vue"
import { workflowStepKeys } from "../shuffle"
import { STEP_DUPLICATE_LABEL, STEP_KEYS_FAILED, STEP_KEYS_HINT, STEP_KEYS_LOADING, STEP_KEYS_UNLISTED } from "../shuffleStepResults"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const OUTPUTS = [{ path: "step_results", type: "object" as const, optional: true }]

function block(
	id: string,
	type: string,
	risk: "read" | "write" | "change",
	over: { bindings?: Record<string, unknown>; foreach?: { node: string; path?: string } | null } = {}
): FlowNode {
	return {
		id,
		type: "playbook",
		position: { x: 0, y: 0 },
		data: {
			def: { type, label: type, category: "enrichment", description: "", inputs: [], required_scopes: [], output_kind: "result", risk, outputs: OUTPUTS },
			bindings: (over.bindings ?? {}) as FlowNode["data"]["bindings"],
			params: {},
			foreach: over.foreach ?? null,
			result: null
		}
	}
}

function listing(label = "Step"): WorkflowListingLike & { apps: { id: string; status: string }[] } {
	return {
		apps: [{ id: "shuffle", status: "ready" }],
		entries: [
			{
				displayName: "Triage",
				identifier: "wf-1",
				meta: {
					kind: "shuffle_workflow",
					shuffle: {
						customer: "acme",
						stepKeys: workflowStepKeys([
							{ key: "Step", label, duplicate_label: true },
							{ key: "Step_2", label, duplicate_label: true },
							{ key: "Get_case", label: "Get case", duplicate_label: false }
						]),
						stepsDetail: [
							{ label: "Step", app: "HTTP", action: "GET", risk: "read" },
							{ label: "Step", app: "HTTP", action: "POST", risk: "read" },
							{ label: "Get case", app: "TheHive 5", action: "get_case", risk: "read" }
						]
					}
				}
			}
		]
	}
}

const CURRENT = block("cur", "shuffle_action_read", "read")

function ctx(nodes: FlowNode[], model: WorkflowListingLike & { apps?: { id: string; status: string }[] } = listing()) {
	return {
		nodes: ref(nodes),
		edges: ref([]),
		nodeLabels: ref(Object.fromEntries(nodes.map(n => [n.id, `${n.id}_block`]))),
		entities: reactive({ ip: "" }),
		ENTITY_TYPES: [{ key: "ip", label: "IP", placeholder: "IP address" }],
		onBindSelect: vi.fn(),
		setNodeRefPath: vi.fn(),
		setItemRefPath: vi.fn(),
		setForeachNode: vi.fn(),
		setForeachPath: vi.fn(),
		cat: { model: ref(model), shuffleCustomer: ref("acme"), load: vi.fn() }
	}
}

const INPUT = { name: "value", label: "Value", kind: "literal" as const, required: false }

async function openBlock(node: FlowNode, others: FlowNode[], blockId: string, model?: WorkflowListingLike & { apps?: { id: string; status: string }[] }) {
	const c = ctx([node, ...others], model)
	const w = mount(DatapathPicker, { props: { node, input: INPUT, mode: "input" }, global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
	const row = w.findAll("button.rb-dp-row").find(b => b.text().includes(`${blockId}_block`))
	if (!row) throw new Error(`no ${blockId} row`)
	await row.trigger("click")
	return { w, c }
}

function stepCard(w: ReturnType<typeof mount>, key: string) {
	const card = w.find(`[data-test=dp-step][data-key=${key}]`)
	if (!card.exists()) throw new Error(`no ${key} card`)
	return card
}

beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
afterEach(() => {
	vi.unstubAllGlobals()
	document.body.innerHTML = ""
})

describe("datapathPicker — a workflow block's steps (SB-16D)", () => {
	it("lists one card per listed step: label in a <bdi>, key, untrusted tag, the repeated-label note", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" } })
		const { w, c } = await openBlock(CURRENT, [wf], "wf")
		const cards = w.findAll("[data-test=dp-step]")
		expect(cards.map(cd => cd.attributes("data-key"))).toEqual(["Step", "Step_2", "Get_case"])
		expect(cards.map(cd => cd.find("bdi").text())).toEqual(["Step", "Step", "Get case"])
		expect(cards.every(cd => cd.find("[data-test=dp-step-untrusted]").exists())).toBe(true)
		expect(stepCard(w, "Step").find("[data-test=dp-step-duplicate]").text()).toBe(STEP_DUPLICATE_LABEL)
		expect(stepCard(w, "Step_2").find("[data-test=dp-step-duplicate]").text()).toBe(STEP_DUPLICATE_LABEL)
		expect(stepCard(w, "Get_case").find("[data-test=dp-step-duplicate]").exists()).toBe(false)
		expect(stepCard(w, "Get_case").text()).toContain("TheHive 5 · get_case")
		expect(c.cat.load).toHaveBeenCalledWith("shuffle")
	})

	it("binds a step's result, status and label", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" } })
		const { w, c } = await openBlock(CURRENT, [wf], "wf")
		await stepCard(w, "Step_2").find("[data-test=dp-step-result]").trigger("click")
		expect(c.onBindSelect).toHaveBeenLastCalledWith(CURRENT, "value", "__node__:wf")
		expect(c.setNodeRefPath).toHaveBeenLastCalledWith(CURRENT, "value", "step_results.Step_2.result")

		const again = await openBlock(CURRENT, [wf], "wf")
		await stepCard(again.w, "Step").find("[data-test=dp-step-status]").trigger("click")
		expect(again.c.setNodeRefPath).toHaveBeenLastCalledWith(CURRENT, "value", "step_results.Step.status")

		const third = await openBlock(CURRENT, [wf], "wf")
		await stepCard(third.w, "Get_case").find("[data-test=dp-step-label]").trigger("click")
		expect(third.c.setNodeRefPath).toHaveBeenLastCalledWith(CURRENT, "value", "step_results.Get_case.label")
	})

	it("fills the custom path with a step's result to type a field of it", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" } })
		const { w, c } = await openBlock(CURRENT, [wf], "wf")
		await stepCard(w, "Step").find("[data-test=dp-step-type]").trigger("click")
		const input = w.find<HTMLInputElement>("input[aria-label='Custom datapath']")
		expect(input.element.value).toBe("step_results.Step.result.")
		expect(c.setNodeRefPath).not.toHaveBeenCalled()
	})

	it("keeps a hostile step label as text", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" } })
		const { w } = await openBlock(CURRENT, [wf], "wf", listing("<img src=x onerror=alert(1)>"))
		expect(w.find("img").exists()).toBe(false)
		expect(stepCard(w, "Step").find("bdi").text()).toBe("<img src=x onerror=alert(1)>")
	})
})

describe("datapathPicker — no listed workflow (SB-16D)", () => {
	const cases: [string, Record<string, unknown>, string][] = [
		["no workflow chosen", {}, STEP_KEYS_HINT],
		["a workflow bound to another block's output", { workflow_id: { node: "x", path: "id" } }, STEP_KEYS_HINT],
		["a workflow not in the listing", { workflow_id: "wf-unlisted" }, STEP_KEYS_UNLISTED]
	]
	for (const [name, bindings, hint] of cases) {
		it(`shows the hint and the declared step_results only: ${name}`, async () => {
			const wf = block("wf", "shuffle_workflow_read", "read", { bindings })
			const { w, c } = await openBlock(CURRENT, [wf], "wf")
			expect(w.find("[data-test=dp-steps-hint]").text()).toContain(hint)
			expect(w.find("[data-test=dp-step]").exists()).toBe(false)
			const leaf = w.findAll(".rb-dp-leaf").find(l => l.text().includes("wf_block:step_results"))
			if (!leaf) throw new Error("no step_results leaf")
			const use = leaf.findAll("button.rb-dp-act").find(b => b.text().includes("Use this field"))
			if (!use) throw new Error("no Use this field")
			await use.trigger("click")
			expect(c.setNodeRefPath).toHaveBeenLastCalledWith(CURRENT, "value", "step_results")
		})
	}

	it("says the steps are loading while the chosen workflow's listing is read, never 'choose the workflow'", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" } })
		const { w, c } = await openBlock(CURRENT, [wf], "wf", { entries: [], apps: [{ id: "shuffle", status: "loading" }] })
		expect(c.cat.load).toHaveBeenCalledWith("shuffle")
		const hint = w.find("[data-test=dp-steps-hint]").text()
		expect(hint).toContain(STEP_KEYS_LOADING)
		expect(hint).not.toContain(STEP_KEYS_HINT)
	})

	it("says Shuffle could not be read when the listing failed", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" } })
		const { w } = await openBlock(CURRENT, [wf], "wf", { entries: [], apps: [{ id: "shuffle", status: "error" }] })
		expect(w.find("[data-test=dp-steps-hint]").text()).toContain(STEP_KEYS_FAILED)
	})

	it("shows no Steps group for a block that isn't a workflow", async () => {
		const action = block("act", "shuffle_action_read", "read", { bindings: { workflow_id: "wf-1" } })
		const { w } = await openBlock(CURRENT, [action], "act")
		expect(w.find("[data-test=dp-steps-hint]").exists()).toBe(false)
		expect(w.find("[data-test=dp-step]").exists()).toBe(false)
	})
})

describe("datapathPicker — steps in a for-each (SB-16D)", () => {
	it("offers a looping workflow block's first item's and first run row's result", async () => {
		const looping = block("wfl", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" }, foreach: { node: "es", path: "events" } })
		const { w, c } = await openBlock(CURRENT, [looping], "wfl")
		expect(w.find("[data-test=dp-steps-row-note]").exists()).toBe(true)
		const card = stepCard(w, "Step")
		expect(card.find("[data-test=dp-step-result]").exists()).toBe(false)
		await card.find("[data-test=dp-step-first-item]").trigger("click")
		expect(c.setNodeRefPath).toHaveBeenLastCalledWith(CURRENT, "value", "items.0.step_results.Step.result")

		const again = await openBlock(CURRENT, [looping], "wfl")
		await stepCard(again.w, "Step").find("[data-test=dp-step-first-run]").trigger("click")
		expect(again.c.setNodeRefPath).toHaveBeenLastCalledWith(CURRENT, "value", "runs.0.step_results.Step.result")
	})

	it("runs the current block once per run row, its ItemRef on the step's result", async () => {
		const looping = block("wfl", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" }, foreach: { node: "es", path: "events" } })
		const { w, c } = await openBlock(CURRENT, [looping], "wfl")
		await stepCard(w, "Step").find("[data-test=dp-step-per-item]").trigger("click")
		expect(c.setForeachNode).toHaveBeenCalledWith(CURRENT, "wfl")
		expect(c.setForeachPath).toHaveBeenCalledWith(CURRENT, "runs")
		expect(c.onBindSelect).toHaveBeenCalledWith(CURRENT, "value", "__item__")
		expect(c.setItemRefPath).toHaveBeenCalledWith(CURRENT, "value", "step_results.Step.result")
	})

	it("never offers Run once per item to a block that can't loop", async () => {
		const looping = block("wfl", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" }, foreach: { node: "es", path: "events" } })
		const writer = block("wr", "shuffle_action_write", "write")
		const { w } = await openBlock(writer, [looping], "wfl")
		expect(stepCard(w, "Step").find("[data-test=dp-step-first-item]").exists()).toBe(true)
		expect(stepCard(w, "Step").find("[data-test=dp-step-per-item]").exists()).toBe(false)
	})

	it("lists each step under Current item when the block loops over a looping workflow block's runs", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" }, foreach: { node: "es", path: "events" } })
		const looped = block("cur", "shuffle_action_read", "read", { foreach: { node: "wf", path: "runs" } })
		const c = ctx([looped, wf])
		const w = mount(DatapathPicker, { props: { node: looped, input: INPUT, mode: "input" }, global: { provide: { [BuilderKey]: c } } })
		const rows = w.findAll("button.rb-dp-row")
		const labels = rows.map(r => r.find(".rb-dp-row-label").text())
		expect(labels).toEqual(expect.arrayContaining(["Current item field", "Step", "Get case"]))
		const getCase = rows.find(r => r.find(".rb-dp-row-label").text() === "Get case")
		if (!getCase) throw new Error("no Get case row")
		expect(getCase.text()).toContain("step_results.Get_case.result")
		expect(getCase.find("[data-test=dp-untrusted]").exists()).toBe(true)
		await getCase.trigger("click")
		expect(c.onBindSelect).toHaveBeenCalledWith(looped, "value", "__item__")
		expect(c.setItemRefPath).toHaveBeenCalledWith(looped, "value", "step_results.Get_case.result")
	})

	it("keeps the whole item for Current item field, and lists no step for a loop over another block", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" } })
		const es = block("es", "event_search", "read")
		const looped = block("cur", "shuffle_action_read", "read", { foreach: { node: "es", path: "events" } })
		const c = ctx([looped, wf, es])
		const w = mount(DatapathPicker, { props: { node: looped, input: INPUT, mode: "input" }, global: { provide: { [BuilderKey]: c } } })
		const labels = w.findAll("button.rb-dp-row").map(r => r.find(".rb-dp-row-label").text())
		expect(labels).toContain("Current item field")
		expect(labels).not.toContain("Get case")
		const item = w.findAll("button.rb-dp-row").find(r => r.text().includes("Current item field"))
		await item?.trigger("click")
		expect(c.setItemRefPath).toHaveBeenCalledWith(looped, "value", "")
	})

	it("lists no step under Current item when the looped workflow block doesn't itself loop (it has no runs)", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" } })
		for (const path of ["runs", "items"]) {
			const looped = block("cur", "shuffle_action_read", "read", { foreach: { node: "wf", path } })
			const c = ctx([looped, wf])
			const w = mount(DatapathPicker, { props: { node: looped, input: INPUT, mode: "input" }, global: { provide: { [BuilderKey]: c } } })
			const labels = w.findAll("button.rb-dp-row").map(r => r.find(".rb-dp-row-label").text())
			expect(labels).toContain("Current item field")
			expect(labels).not.toContain("Get case")
			expect(w.find("[data-test=dp-item-steps-hint]").exists()).toBe(false)
			w.unmount()
		}
	})

	it("reads the Shuffle listing for a block looping over a workflow block, and lists the steps once it arrives", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" }, foreach: { node: "es", path: "events" } })
		const looped = block("cur", "event_search", "read", { foreach: { node: "wf", path: "runs" } })
		const c = ctx([looped, wf], { entries: [], apps: [{ id: "shuffle", status: "loading" }] })
		const w = mount(DatapathPicker, { props: { node: looped, input: INPUT, mode: "input" }, global: { provide: { [BuilderKey]: c } } })
		expect(c.cat.load).toHaveBeenCalledWith("shuffle")
		expect(w.find("[data-test=dp-item-steps-hint]").text()).toContain(STEP_KEYS_LOADING)
		expect(w.findAll("button.rb-dp-row").map(r => r.find(".rb-dp-row-label").text())).not.toContain("Get case")
		c.cat.model.value = listing()
		await w.vm.$nextTick()
		expect(w.find("[data-test=dp-item-steps-hint]").exists()).toBe(false)
		expect(w.findAll("button.rb-dp-row").map(r => r.find(".rb-dp-row-label").text())).toEqual(expect.arrayContaining(["Step", "Get case"]))
	})

	it("keeps a hostile step label as text in the Current item rows", async () => {
		const wf = block("wf", "shuffle_workflow_read", "read", { bindings: { workflow_id: "wf-1" }, foreach: { node: "es", path: "events" } })
		const looped = block("cur", "shuffle_action_read", "read", { foreach: { node: "wf", path: "runs" } })
		const c = ctx([looped, wf], listing("<img src=x onerror=alert(1)>"))
		const w = mount(DatapathPicker, { props: { node: looped, input: INPUT, mode: "input" }, global: { provide: { [BuilderKey]: c } } })
		expect(w.find("img").exists()).toBe(false)
		expect(w.text()).toContain("<img src=x onerror=alert(1)>")
	})
})
