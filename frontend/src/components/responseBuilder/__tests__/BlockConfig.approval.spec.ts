/**
 * A block's settings (BlockConfig, the right pane's Block tab in Build) and its decisions in a run (BlockDecisions:
 * the approval card of D07, acceptance 4, the prompt, the recovery card and a sub-playbook's inner cards, which
 * BlockConfig used to render above its fields and the Run pane now shows under the block's timeline row). A dry run
 * never queues an approval (the executor settles change nodes as "would execute"), so the only way to prove the
 * card is to mount it over a stub builder context whose block carries an `awaiting_approval` result. No real run
 * is launched.
 */
import type { Stubs } from "@vue/test-utils"
import { DOMWrapper, flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref, unref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { PROMPT_TAINT_LEAD, PROMPT_TAINT_TITLE } from "../approvalsQueue"
import BlockConfig from "../BlockConfig.vue"
import BlockDecisions from "../BlockDecisions.vue"
import { DUPLICATE_BLOCK_NAMES, INVALID_BLOCK_NAME, validName } from "../blockNames"
import { buildCatalog } from "../catalog"
import { fixtureSources } from "./fixtures/catalogSources"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

// The "Change action" catalogue is a heavy child; stub it so a test can emit a picked entry directly. The
// existing approval tests never open the picker, so this stub is inert for them.
vi.mock("../AppsBrowser.vue", () => ({
	default: defineComponent({
		name: "AppsBrowser",
		props: { catalog: { type: Object, default: null }, density: String, pick: Boolean, scopeAppId: { type: String, default: null } },
		emits: ["pick", "add"],
		setup: () => () => h("div", { class: "appsbrowser-stub" })
	})
}))

function must<T>(v: T | null | undefined, what: string): T {
	if (v === null || v === undefined) throw new Error(`missing fixture: ${what}`)
	return v
}

// A real catalogue model (from the lab fixtures) so a block's chosen action resolves to its documentation.
const MODEL = buildCatalog(fixtureSources())
const ACTIONS_APP = must(MODEL.apps.find(a => a.id === "copilot_actions"), "copilot_actions app")
const VELO_APP = must(MODEL.apps.find(a => a.id === "velociraptor"), "velociraptor app")
const ACTION = must(ACTIONS_APP.entries.find(e => e.meta.kind === "action" && !!e.description), "a described CoPilot Action")
const ACTION2 = must(ACTIONS_APP.entries.find(e => e.meta.kind === "action" && e.identifier !== ACTION.identifier), "a second action")
const VELO_ARTIFACT = must(VELO_APP.entries.find(e => e.meta.kind === "artifact"), "a Velociraptor artifact")
const VELO_COMMAND = must(VELO_APP.entries.find(e => e.meta.kind === "respond"), "a Velociraptor command")

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

function changeNode() {
	return {
		id: "q1",
		data: {
			def: { label: "Quarantine host", description: "Isolate the endpoint", risk: "change", type: "velociraptor_quarantine", inputs: [] },
			bindings: {},
			params: {},
			result: { status: "awaiting_approval", can_decide: true, can_withdraw: false, data: { untrusted_inputs: { hostname: "host_details_1" } } }
		}
	}
}

function stub(over: Record<string, unknown> = {}) {
	const node = ref(changeNode())
	return {
		selectedNode: node,
		selectedId: ref<string | null>("q1"),
		duplicateNode: vi.fn(),
		removeNode: vi.fn(),
		untrustedInputs: (n: any) => Object.entries(n.data.result.data.untrusted_inputs).map(([input, source]) => ({ input, source })),
		approvingId: ref<string | null>(null),
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		// D27-D29: the approval card's own context (decisions by can_decide / can_withdraw, notices, expiry)
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: () => null,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		lastPollAt: ref(Date.now()),
		promptQuestion: () => "",
		promptOptions: () => [],
		respondingId: ref<string | null>(null),
		respondPrompt: vi.fn(),
		// D09 Info tab helpers (the Name field moved into the Info tab)
		blockNameError: () => "",
		setBlockName: vi.fn(),
		useAutoName: vi.fn(),
		setBlockNotes: vi.fn(),
		BLOCK_NOTES_MAX: 500,
		// D15 belt-and-braces: the panel optional-chains these, but a richer stub is more robust
		nodes: computed(() => [node.value]),
		edges: ref([]),
		customerCode: ref(""),
		runStatus: ref(null),
		cat: { model: ref({ apps: [], entries: [], byKey: new Map() }) },
		blockRef: (id: string) => id,
		currentArtifact: () => "",
		currentAction: () => "",
		selectedActionDesc: () => "",
		selectedActionParams: () => [],
		selectedArtifactParams: () => [],
		onSelectArtifact: vi.fn(),
		onSelectAction: vi.fn(),
		paramValue: () => "",
		setParam: vi.fn(),
		setActionParam: vi.fn(),
		actionsUnavailableText: ref(""),
		actionCatalog: ref([]),
		actionCatalogLoading: ref(false),
		isSubplaybookInput: () => false,
		playbookOptionsLoading: ref(false),
		currentSubplaybook: () => "",
		subplaybookOptions: ref([]),
		onSelectSubplaybook: vi.fn(),
		subplaybookLabel: () => "",
		foreachNodeOptions: () => [],
		setForeachNode: vi.fn(),
		foreachText: () => "",
		setForeachPath: vi.fn(),
		outgoingEdges: () => [],
		setEdgeBranch: vi.fn(),
		EDGE_BRANCH_OPTIONS: [],
		removeEdgeById: vi.fn(),
		...over
	} as Record<string, unknown>
}

function render(ctx: Record<string, unknown>) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx } } })
}

/** The block's decisions in a run (the Run pane mounts them under the block's timeline row): the context's selected block. */
function renderDecisions(ctx: Record<string, unknown>) {
	return mount(BlockDecisions, { props: { node: unref(ctx.selectedNode) as any }, global: { provide: { [BuilderKey]: ctx } } })
}

/** Mount with child stubs (e.g. BindingField) so a test need not supply its builder-context writers. */
function renderStub(ctx: Record<string, unknown>, stubs: Stubs) {
	return mount(BlockConfig, { global: { provide: { [BuilderKey]: ctx }, stubs } })
}

/** Click the first button whose text matches (avoids a non-null assertion at each call site). */
async function clickButton(w: ReturnType<typeof render> | ReturnType<typeof renderDecisions>, pred: (text: string) => boolean) {
	const btn = w.findAll("button").find(b => pred(b.text()))
	if (!btn) throw new Error("no button matched the predicate")
	await btn.trigger("click")
}

/**
 * Open the header's "more" menu (rename, notes, block id: where the Name field lives) and return its panel. The menu is
 * a popover, teleported to the body: the last one in the document is this wrapper's.
 */
async function openInfo(w: ReturnType<typeof render>): Promise<DOMWrapper<Element>> {
	await w.find("[data-test=cfg-more]").trigger("click")
	await flushPromises()
	const panels = document.body.querySelectorAll("[data-test=cfg-more-panel]")
	const panel = panels[panels.length - 1]
	if (!panel) throw new Error("the more menu did not open")
	return new DOMWrapper(panel)
}

describe("blockDecisions approval card", () => {
	it("shows the awaiting-approval card with the untrusted input, and Approve calls the backend with the node id", async () => {
		const ctx = stub()
		const w = renderDecisions(ctx)
		// the card's first line names the block; its lock glyph says the state in words
		expect(w.find(".rb-approval-title").text()).toBe("Quarantine host")
		expect(w.find(".rb-approval-glyph").attributes("aria-label")).toBe("Awaiting approval")
		expect(w.text()).toContain("Approve & run")
		// the untrusted input and its source block are named for the approver to verify
		expect(w.text()).toContain("hostname")
		expect(w.text()).toContain("host_details_1")
		const approve = w.findAll("button").find(b => b.text().includes("Approve & run"))
		expect(approve).toBeTruthy()
		await approve?.trigger("click")
		expect(ctx.approveNode).toHaveBeenCalledWith("q1")
	})

	it("locks the card when the server says this caller can't decide (D28: can_decide, never a role guess)", () => {
		const node = changeNode()
		node.data.result = { ...node.data.result, can_decide: false, can_withdraw: false }
		const w = renderDecisions(stub({ selectedNode: ref(node) }))
		expect(w.text()).toContain("An admin or responder with access to this run's customer and host decides this action.")
		expect(w.findAll("button").some(b => b.text().includes("Approve & run"))).toBe(false)
		expect(w.findAll("button").some(b => b.text().trim() === "Deny")).toBe(false)
	})

	it("the block's settings carry no decision card: the header reads its status, and the decision is taken in the Run pane", () => {
		const w = render(stub())
		expect(w.find(".rb-cfg-status").text()).toContain("Awaiting approval")
		expect(w.find(".rb-approval").exists()).toBe(false)
		expect(w.findAll("button").some(b => b.text().includes("Approve & run") || b.text().trim() === "Deny")).toBe(false)
	})

	it("a block with no result, or one that waits for nobody, renders no decisions at all", () => {
		for (const result of [null, { status: "ok", summary: "done" }, { status: "error", summary: "boom" }]) {
			const node = { ...changeNode(), data: { ...changeNode().data, result } }
			const w = renderDecisions(stub({ selectedNode: ref(node) }))
			expect(w.find(".rb-decisions").exists()).toBe(false)
			expect(w.findAll("button")).toHaveLength(0)
		}
	})
})

// The Info section's Name field (D09 acceptance 3): the box holds a local draft so an invalid, duplicate or
// empty value stays visible with its matching inline refusal, and only a valid, free name is committed —
// `login_check` can be typed past a sibling named `login` instead of reverting at `login`.
describe("blockConfig name field", () => {
	function nameInputOf(panel: DOMWrapper<Element>) {
		return panel.find('input[placeholder="block name"]')
	}

	it("keeps what is typed, shows the inline refusal for an invalid or duplicate name, and commits only a free one", async () => {
		const setBlockName = vi.fn()
		const w = render(stub({ blockNameError: (_n: unknown, d: string) => validName(d, new Set(["login"])), setBlockName }))
		const panel = await openInfo(w)
		const input = nameInputOf(panel)

		// a space is invalid — the field keeps "has space", the refusal shows, nothing is committed
		await input.setValue("has space")
		expect((input.element as HTMLInputElement).value).toBe("has space")
		expect(panel.find(".rb-field-err").text()).toBe(INVALID_BLOCK_NAME)
		expect(setBlockName).not.toHaveBeenCalled()

		// a growing prefix equal to a sibling ("login") is a duplicate — refused inline, the text stays
		await input.setValue("login")
		expect((input.element as HTMLInputElement).value).toBe("login")
		expect(panel.find(".rb-field-err").text()).toBe(DUPLICATE_BLOCK_NAMES)
		expect(setBlockName).not.toHaveBeenCalled()

		// typing past the collision reaches a free name — it commits and the refusal clears
		await input.setValue("login_check")
		expect((input.element as HTMLInputElement).value).toBe("login_check")
		expect(panel.find(".rb-field-err").exists()).toBe(false)
		expect(setBlockName).toHaveBeenLastCalledWith(expect.anything(), "login_check")
	})

	it("use auto name clears a stale refusal and asks the builder for the auto name", async () => {
		const useAutoName = vi.fn()
		const w = render(stub({ blockNameError: (_n: unknown, d: string) => validName(d, new Set()), useAutoName }))
		const panel = await openInfo(w)
		const input = nameInputOf(panel)
		await input.setValue("bad name")
		expect(panel.find(".rb-field-err").exists()).toBe(true)
		const btn = panel.findAll("button").find(b => b.text().includes("Use auto name"))
		await btn?.trigger("click")
		expect(useAutoName).toHaveBeenCalledTimes(1)
		expect(panel.find(".rb-field-err").exists()).toBe(false)
	})
})

// Acceptance 1: a CoPilot Action block shows its description and every parameter self-explained.
describe("blockConfig configure tab — action card + parameters", () => {
	function actionNode(params: Record<string, unknown> = { ip: "203.0.113.5" }) {
		return ref({
			id: "a1",
			data: {
				def: { label: "Run a response action", description: "Runs a CoPilot response action.", risk: "change", type: "copilot_action", inputs: [] },
				bindings: {},
				params,
				result: null
			}
		})
	}

	it("shows the action's description and, per parameter, help, type, Required/Optional and Default", () => {
		const node = actionNode()
		const w = render(
			stub({
				selectedNode: node,
				nodes: computed(() => [node.value]),
				cat: { model: ref(MODEL) },
				currentAction: () => ACTION.identifier,
				selectedActionParams: () => [
					{ name: "ip", label: "IP address", type: "string", required: true, description: "The address to unblock", default: "203.0.113.5", enum: null },
					{ name: "comment", label: "Comment", type: "string", required: false, description: "An optional note", default: "", enum: null }
				]
			})
		)
		expect(w.find(".rb-action-card").exists()).toBe(true)
		expect(w.text()).toContain(ACTION.displayName)
		expect(w.find(".rb-action-desc").exists()).toBe(true)
		// every parameter is self-explaining — nothing is a bare id
		expect(w.text()).toContain("IP address")
		expect(w.text()).toContain("Required")
		expect(w.text()).toContain("Optional")
		expect(w.text()).toContain("string")
		expect(w.text()).toContain("The address to unblock")
		expect(w.text()).toContain("Default: 203.0.113.5")
	})

	it("shows a long description's first sentence, and the rest under More", async () => {
		const node = actionNode()
		const lead = "Reads the host's running processes and keeps what each one was started with."
		const rest = `Only a host of this customer. ${"It never changes the host. ".repeat(4)}`.trim()
		node.value.data.def = { ...node.value.data.def, description: `${lead} ${rest} Needs approval.`, type: "logic_x" }
		node.value.data.params = {}
		const w = render(stub({ selectedNode: node, nodes: computed(() => [node.value]), currentAction: () => null, selectedActionParams: () => [] }))
		const desc = w.get("[data-test='cfg-desc']")
		expect(desc.get("span").text()).toBe(lead)
		const more = w.get("[data-test='cfg-desc-more']")
		expect(more.attributes("aria-expanded")).toBe("false")
		await more.trigger("click")
		// whole, but for the "Needs approval." its own notice says
		expect(desc.get("span").text()).toBe(`${lead} ${rest}`)
		expect(more.attributes("aria-expanded")).toBe("true")
	})
})

// Acceptance 2: "Change action" opens the catalogue scoped to this app, and picking an action sets the block
// to the new identifier after confirming the parameter reset; a mismatched kind is ignored (acceptance 9).
describe("blockConfig change action", () => {
	it("picks a new action and, after confirming the reset, sets the block to the new identifier", async () => {
		const node = ref({
			id: "a1",
			data: { def: { label: "Run a response action", risk: "change", type: "copilot_action", inputs: [] }, bindings: {}, params: { ip: "1.1.1.1" }, result: null }
		})
		const onSelectAction = vi.fn()
		const w = render(stub({ selectedNode: node, nodes: computed(() => [node.value]), cat: { model: ref(MODEL) }, currentAction: () => ACTION2.identifier, onSelectAction }))
		await clickButton(w, t => t.includes("Change action"))
		await w.findComponent({ name: "AppsBrowser" }).vm.$emit("pick", ACTION)
		expect(w.text()).toContain("clears the parameters")
		await clickButton(w, t => t.trim() === "Continue")
		expect(onSelectAction).toHaveBeenCalledWith(node.value, ACTION.identifier)
	})

	it("ignores a picked entry whose kind doesn't match the block (a command can't become a collect artifact)", async () => {
		const node = ref({
			id: "c1",
			data: { def: { label: "Collect an artifact", risk: "read", type: "velociraptor_collect", inputs: [] }, bindings: {}, params: {}, result: null }
		})
		const onSelectArtifact = vi.fn()
		const w = render(stub({ selectedNode: node, nodes: computed(() => [node.value]), cat: { model: ref(MODEL) }, currentArtifact: () => "", onSelectArtifact }))
		await clickButton(w, t => t.includes("Choose an artifact"))
		await w.findComponent({ name: "AppsBrowser" }).vm.$emit("pick", VELO_COMMAND) // a respond entry — wrong kind
		expect(onSelectArtifact).not.toHaveBeenCalled()
		await w.findComponent({ name: "AppsBrowser" }).vm.$emit("pick", VELO_ARTIFACT) // the right kind applies
		expect(onSelectArtifact).toHaveBeenCalledWith(node.value, VELO_ARTIFACT.identifier)
	})
})

// Acceptance 6: deny and prompt answers still work.
describe("blockDecisions deny + prompt", () => {
	it("deny calls the backend with the node id", async () => {
		const ctx = stub()
		const w = renderDecisions(ctx)
		await clickButton(w, t => t.trim() === "Deny")
		expect(ctx.denyNode).toHaveBeenCalledWith("q1")
	})

	it("renders a prompt's question and options, and answering calls respondPrompt", async () => {
		const node = ref({
			id: "p1",
			data: { def: { label: "Ask the analyst", risk: "prompt", type: "prompt", inputs: [] }, bindings: {}, params: {}, result: { status: "awaiting_prompt" } }
		})
		const respondPrompt = vi.fn()
		const w = renderDecisions(
			stub({ selectedNode: node, nodes: computed(() => [node.value]), promptQuestion: () => "Isolate the host?", promptOptions: () => ["Yes", "No"], respondPrompt })
		)
		expect(w.text()).toContain("Isolate the host?")
		await clickButton(w, t => t.trim() === "Yes")
		expect(respondPrompt).toHaveBeenCalledWith("p1", "Yes")
	})
})

// Acceptance 5: a command bound to untrusted data warns among the block's fields and lists the chain in Advanced.
describe("blockConfig taint warning + data-safety chain", () => {
	it("names the untrusted origin in the warning under the fields and in the Advanced chain", async () => {
		const host = { id: "host1", data: { def: { type: "agent_info", taint: "untrusted", inputs: [] }, bindings: {}, foreach: null } }
		const cmd = ref({
			id: "cmd1",
			data: {
				def: { label: "Run a command", risk: "change", type: "velociraptor_command", inputs: [{ name: "command", label: "Command", kind: "literal", required: true }] },
				bindings: { command: { node: "host1", path: "" } },
				params: {},
				result: null,
				foreach: null
			}
		})
		const w = renderStub(
			stub({ selectedNode: cmd, nodes: ref([cmd.value, host]), blockRef: (id: string) => (id === "host1" ? "host_details_1" : id) }),
			{ BindingField: true }
		)
		// among the fields: the refused-input warning names the command input and the untrusted origin
		expect(w.find(".rb-taint-warn").exists()).toBe(true)
		expect(w.find(".rb-taint-warn").text()).toContain("command")
		expect(w.find(".rb-taint-warn").text()).toContain("host_details_1")
		// Advanced (a disclosure at the end, closed until opened): the data-safety chain lists the same origin
		expect(w.find(".rb-chain-list").exists()).toBe(false)
		await w.find("[data-test=cfg-disc-advanced]").trigger("click")
		expect(w.find(".rb-chain-list").text()).toContain("host_details_1")
	})
})

// Review fix: one decision at a time is visible on the prompt too: every option is disabled while any decision is
// in flight, and only the option chosen spins.
describe("blockDecisions prompt answers and the one-decision guard", () => {
	function promptNode() {
		return {
			id: "p1",
			data: {
				def: { label: "Ask the analyst", risk: "prompt", type: "prompt", inputs: [] },
				bindings: {},
				params: {},
				result: { status: "awaiting_prompt", data: { question: "Contain?", options: ["contain", "ignore"] } }
			}
		}
	}
	function options(w: ReturnType<typeof renderDecisions>) {
		return w.findAll(".rb-prompt-actions button")
	}

	it("disables every option while another decision is in flight", () => {
		const node = ref(promptNode())
		const w = renderDecisions(
			stub({ selectedNode: node, nodes: computed(() => [node.value]), promptOptions: () => ["contain", "ignore"], deciding: ref({ nodeId: "q1", kind: "approve" }) })
		)
		expect(options(w).length).toBe(2)
		for (const b of options(w)) expect(b.attributes("disabled")).toBeDefined()
	})

	it("spins only the option being answered", () => {
		const node = ref(promptNode())
		const w = renderDecisions(
			stub({ selectedNode: node, nodes: computed(() => [node.value]), promptOptions: () => ["contain", "ignore"], deciding: ref({ nodeId: "p1", kind: "respond", option: "ignore" }) })
		)
		const [contain, ignore] = options(w)
		expect(ignore.attributes("aria-busy")).toBe("true")
		expect(contain.attributes("aria-busy")).toBeUndefined()
	})

	it("leaves the options enabled when nothing is being decided", () => {
		const node = ref(promptNode())
		const w = renderDecisions(stub({ selectedNode: node, nodes: computed(() => [node.value]), promptOptions: () => ["contain", "ignore"] }))
		expect(options(w).length).toBe(2)
		for (const b of options(w)) expect(b.attributes("disabled")).toBeUndefined()
	})
})

// --- D24: a sub-playbook block carries a rolled-up result: no card of its own, its inner list in its decisions
describe("sub-playbook block (D24)", () => {
	function subNode(status: string) {
		return ref({
			id: "sp",
			data: {
				def: { label: "Sub-playbook", risk: "logic", type: "subplaybook", inputs: [] },
				bindings: {},
				params: {},
				result: { node_id: "sp", node_type: "subplaybook", status, summary: "0/5 inner", data: null, can_decide: false, can_withdraw: false, inner_rollup: { settled: 0, total: 5 } }
			}
		})
	}

	for (const status of ["awaiting_approval", "awaiting_prompt", "running"]) {
		it(`a rolled-up '${status}' renders no card of its own, and the header reads the rollup`, () => {
			const node = subNode(status)
			const ctx = stub({ selectedNode: node, nodes: computed(() => [node.value]), promptOptions: () => ["Yes"], promptQuestion: () => "Contain?" })
			const d = renderDecisions(ctx)
			expect(d.findAll("button").some(b => b.text().includes("Approve & run"))).toBe(false)
			expect(d.find(".rb-prompt").exists()).toBe(false)
			expect(d.find(".rb-approval").exists()).toBe(false)
			expect(render(ctx).find(".rb-cfg-lastrun").text()).toContain("0/5 inner")
		})
	}

	it("lists the inner blocks in the block's decisions, with an inner prompt's card", async () => {
		const node = subNode("awaiting_prompt")
		const respondPrompt = vi.fn()
		const rows = [
			{
				nodeId: "sp/ask",
				run: { node_id: "sp/ask", node_type: "prompt", status: "awaiting_prompt", summary: "", data: { question: "Contain this host?", options: ["Quarantine", "Skip"] } },
				label: "Prompt",
				path: null,
				hasCard: true,
				risk: "prompt",
				untrusted: [],
				prompt: { question: "Contain this host?", options: ["Quarantine", "Skip"] }
			}
		]
		const w = renderDecisions(stub({ selectedNode: node, nodes: computed(() => [node.value]), subplaybookInner: () => rows, innerFocusId: ref(null), respondPrompt }))
		expect(w.find(".rb-inner").exists()).toBe(true)
		expect(w.find(".rb-inner").text()).toContain("Inside this sub-playbook")
		expect(w.find(".rb-inner").text()).toContain("0/5 inner")
		expect(w.find(".rb-inner").text()).toContain("Contain this host?")
		await w.findAll(".rb-inner .rb-prompt-actions button").find(b => b.text().trim() === "Skip")?.trigger("click")
		expect(respondPrompt).toHaveBeenCalledWith("sp/ask", "Skip")
	})
})

// D32: a bool artifact parameter shows the artifact's default while unset (Default / On / Off), and writes exactly
// what the switch wrote: 'true' / 'false', or '' (dropped from the parameters) for Default.
describe("blockConfig bool parameter (D32)", () => {
	function collectNode(params: Record<string, string> = {}) {
		return ref({
			id: "v1",
			data: { def: { label: "Collect an artifact", risk: "read", type: "velociraptor_collect", inputs: [] }, bindings: {}, params, result: null }
		})
	}
	const UPLOAD = [{ name: "Upload", label: "Upload", type: "bool", required: false, description: "", default: "Y", enum: null }]

	it("an unset bool defaulting to Y shows On, marked as the default, until changed", async () => {
		const node = collectNode()
		const setParam = vi.fn()
		const w = render(
			stub({ selectedNode: node, nodes: computed(() => [node.value]), cat: { model: ref(MODEL) }, selectedArtifactParams: () => UPLOAD, paramValue: () => "", setParam })
		)
		const pressed = w.findAll(".rb-boolp-seg button").find(b => b.attributes("aria-pressed") === "true")
		expect(pressed?.text()).toBe("Default (On)")
		expect(w.find(".rb-boolp-state").text()).toBe("On (default)")
		expect(w.text()).toContain("Default: Y")
		await clickButton(w, t => t.trim() === "Off")
		expect(setParam).toHaveBeenLastCalledWith(node.value, "Upload", "false")
		await clickButton(w, t => t.trim() === "On")
		expect(setParam).toHaveBeenLastCalledWith(node.value, "Upload", "true")
		await clickButton(w, t => t.trim() === "Default (On)")
		expect(setParam).toHaveBeenLastCalledWith(node.value, "Upload", "")
	})

	it("an explicit false shows Off pressed", () => {
		const node = collectNode({ Upload: "false" })
		const w = render(
			stub({ selectedNode: node, nodes: computed(() => [node.value]), cat: { model: ref(MODEL) }, selectedArtifactParams: () => UPLOAD, paramValue: () => "false" })
		)
		const pressed = w.findAll(".rb-boolp-seg button").find(b => b.attributes("aria-pressed") === "true")
		expect(pressed?.text()).toBe("Off")
		expect(w.find(".rb-boolp-state").text()).toBe("Off")
	})
})

// D34: an interrupted write block carries the recovery card (in its decisions) with only the outcomes the server
// offers, and a re-run block shows its attempt in its settings' header.
describe("interrupted block (D34)", () => {
	function commentNode(result: Record<string, unknown>) {
		return ref({
			id: "c1",
			data: { def: { label: "Comment on the alert", risk: "write", type: "alert_comment", inputs: [] }, bindings: {}, params: {}, result }
		})
	}

	it("shows 'Outcome unknown — it may have run' with Re-run and Skip, and Re-run asks the builder to settle c1", async () => {
		const node = commentNode({
			node_id: "c1",
			node_type: "alert_comment",
			status: "interrupted",
			summary: "",
			data: { may_have_run: true, restarted: true },
			can_settle: true,
			settle_outcomes: ["rerun", "skip"]
		})
		const settleBlock = vi.fn()
		const ctx = stub({ selectedNode: node, selectedId: ref("c1"), nodes: computed(() => [node.value]), runStatus: ref({ status: "interrupted", dry_run: false }), settleBlock, untrustedInputs: () => [] })
		const w = renderDecisions(ctx)
		expect(w.text()).toContain("Outcome unknown — it may have run")
		expect(render(ctx).find(".rb-cfg-status").text()).toContain("Interrupted — may have run")
		await clickButton(w, t => t.trim() === "Re-run")
		expect(settleBlock).toHaveBeenCalledWith("c1", "rerun")
		await clickButton(w, t => t.trim() === "Skip")
		expect(settleBlock).toHaveBeenLastCalledWith("c1", "skip")
	})

	it("offers no button when the server didn't (can_settle false), and says who can", () => {
		const node = commentNode({ node_id: "c1", node_type: "alert_comment", status: "interrupted", summary: "", data: { may_have_run: true }, can_settle: false, settle_outcomes: [] })
		const w = renderDecisions(stub({ selectedNode: node, selectedId: ref("c1"), nodes: computed(() => [node.value]), runStatus: ref({ status: "interrupted" }), untrustedInputs: () => [] }))
		expect(w.findAll("button").some(b => b.text().trim() === "Re-run" || b.text().trim() === "Skip")).toBe(false)
		expect(w.text()).toContain("Only the run's launcher, an admin or someone who can decide one of its blocks can re-run or skip it.")
	})

	it("a block re-run once shows 'Re-run attempt 1' in the header", () => {
		const node = commentNode({ node_id: "c1", node_type: "alert_comment", status: "ok", summary: "Comment posted", attempt: 1 })
		const w = render(stub({ selectedNode: node, selectedId: ref("c1"), nodes: computed(() => [node.value]) }))
		expect(w.find(".rb-cfg-attempt").text()).toBe("Re-run attempt 1")
	})
})

// DE-3: the block panel's head reads a dry run's executed block (a sub-playbook rollup included) as "Would run" in the
// info tone, never the green "OK".
describe("blockConfig head: a dry run (DE-3)", () => {
	function blockWith(result: Record<string, unknown>) {
		return ref({
			id: "c1",
			data: { def: { label: "Comment on the alert", risk: "write", type: "alert_comment", inputs: [] }, bindings: {}, params: {}, result }
		})
	}
	function head(result: Record<string, unknown>) {
		const node = blockWith(result)
		const w = render(stub({ selectedNode: node, selectedId: ref("c1"), nodes: computed(() => [node.value]), untrustedInputs: () => [] }))
		return w.find(".rb-cfg-status")
	}

	it("a dry-run ok block reads 'Would run' (info)", () => {
		const s = head({ node_id: "c1", node_type: "alert_comment", status: "ok", summary: "Dry run — would execute", data: { dry_run: true } })
		expect(s.text()).toContain("Would run")
		expect(s.classes()).toContain("tone-info")
		expect(s.classes()).not.toContain("tone-success")
	})

	it("a dry run's sub-playbook rollup (no data) reads 'Would run'; one with a refused inner block 'Would be refused'", () => {
		const base = { node_id: "c1", node_type: "subplaybook", status: "ok", summary: "1/1 inner", data: null, inner_rollup: { settled: 1, total: 1 } }
		const s = head({ ...base, dry_run_rollup: { refused: 0 } })
		expect(s.text()).toContain("Would run")
		expect(s.classes()).toContain("tone-info")
		const r = head({ ...base, dry_run_rollup: { refused: 1 } })
		expect(r.text()).toContain("Would be refused")
		expect(r.classes()).toContain("tone-warning")
	})

	it("a live ok block still reads 'OK' (success)", () => {
		const s = head({ node_id: "c1", node_type: "alert_comment", status: "ok", summary: "Comment posted", data: {} })
		expect(s.text()).toContain("OK")
		expect(s.classes()).toContain("tone-success")
	})
})

// DE-5: opening a block's settings (a double-click on the block in Build, "Configure") bumps the builder's
// configureRequest: the settings show from their top, the "more" menu (rename, notes, block id) closed.
describe("blockConfig: opened on its settings by a double-click (DE-5)", () => {
	it("closes the more menu when configureRequest moves, and scrolls the settings back to their top", async () => {
		const configureRequest = ref(0)
		const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: stub({ configureRequest }) } }, attachTo: document.body })
		const more = w.find("[data-test=cfg-more]")
		expect(more.attributes("aria-expanded")).toBe("false")
		await openInfo(w)
		expect(more.attributes("aria-expanded")).toBe("true")
		const body = w.find(".rb-cfg-body").element
		body.scrollTop = 120
		configureRequest.value++
		await w.vm.$nextTick()
		expect(more.attributes("aria-expanded")).toBe("false")
		expect(body.scrollTop).toBe(0)
		// the body still reads the block's status; its approval card is the Run pane's (BlockDecisions)
		expect(w.find(".rb-cfg-status").text()).toContain("Awaiting approval")
		w.unmount()
	})
})

// RB-39D: the top-level run page path (BlockDecisions -> NodeCards): an awaiting prompt row whose untrusted_inputs names
// its question shows the queue's note in the prompt card; the same row without the field shows none.
describe("blockDecisions prompt card: the question's fetched data (RB-39D)", () => {
	function taintedPrompt(untrusted?: Record<string, unknown>) {
		const result: Record<string, unknown> = { status: "awaiting_prompt", data: { question: "Contain?", options: ["contain", "ignore"] } }
		if (untrusted) result.untrusted_inputs = untrusted
		return ref({ id: "p1", data: { def: { label: "Ask the analyst", risk: "prompt", type: "prompt", inputs: [] }, bindings: {}, params: {}, result } })
	}

	it("shows the note naming the source block above the options", () => {
		const node = taintedPrompt({ question: { block_id: "fetch1", block_name: "agent_info_1", block_type: "agent_info" } })
		const w = renderDecisions(stub({ selectedNode: node, nodes: computed(() => [node.value]), promptOptions: () => ["contain", "ignore"] }))
		const note = w.find(".rb-prompt [data-test=untrusted-note]")
		expect(note.exists()).toBe(true)
		expect(note.text()).toContain(PROMPT_TAINT_TITLE)
		expect(note.text()).toContain(PROMPT_TAINT_LEAD)
		expect(note.text()).toContain("agent_info_1")
		const actions = w.find(".rb-prompt-actions")
		expect(note.element.compareDocumentPosition(actions.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
	})

	it("names a block given by id only from the run's block names", () => {
		const node = taintedPrompt({ question: "fetch1" })
		const w = renderDecisions(
			stub({ selectedNode: node, nodes: computed(() => [node.value]), promptOptions: () => ["contain", "ignore"], runLabels: ref({ fetch1: "host_lookup" }) })
		)
		const note = w.find(".rb-prompt [data-test=untrusted-note]")
		expect(note.text()).toContain("host_lookup")
		expect(note.text()).not.toContain("fetch1")
	})

	it("shows no note without the field", () => {
		const node = taintedPrompt()
		const w = renderDecisions(stub({ selectedNode: node, nodes: computed(() => [node.value]), promptOptions: () => ["contain", "ignore"] }))
		expect(w.find(".rb-prompt").exists()).toBe(true)
		expect(w.find("[data-test=untrusted-note]").exists()).toBe(false)
	})
})
