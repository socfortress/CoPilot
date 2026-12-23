/**
 * RB-33: every control in a block's settings, its "more" menu and Advanced has an accessible name tied to its visible label
 * (label for + an input id, or aria-labelledby where naive's focusable element isn't the input): the value boxes and
 * selects of a read block, a Decision, a Format (its slots named "Slot N"), a Shuffle action's arguments ("Argument
 * url") and a for-each block's current-item field; help and error text tied with aria-describedby; ids unique per
 * instance, each reference resolving to exactly one element.
 */
import type { VueWrapper } from "@vue/test-utils"
import type { PlaybookBinding, PlaybookNodeType, PlaybookParamRow } from "@/types/playbooks.d"
import { DOMWrapper, flushPromises, mount } from "@vue/test-utils"
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, nextTick, ref, withDirectives } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import BlockConfig from "../BlockConfig.vue"
import { buildCatalog } from "../catalog"
import { fieldNamePrefix } from "../fieldNames"
import { OPTIONAL_SWITCH_LABEL } from "../optionalBindings"
import { idList, SELECT_FOCUS_SELECTOR, vSelectLabel } from "../selectLabel"
import { DECISION, FORMAT } from "./fixtures/logicBlocks"
import { CUSTOMER, shuffleDefs, shuffleSources } from "./fixtures/shuffle"

const api = vi.hoisted(() => ({ pickers: vi.fn(() => Promise.resolve({ data: { event_sources: [], assignees: [], tags: [], truncated: [], unavailable: [] } })) }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../AppsBrowser.vue", () => ({ default: defineComponent({ name: "AppsBrowser", setup: () => () => h("div") }) }))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
const mounted: VueWrapper[] = []
afterEach(() => {
	mounted.splice(0).forEach(w => w.unmount())
})
afterAll(() => vi.unstubAllGlobals())

const VT_DEF: PlaybookNodeType = {
	type: "virustotal_ioc",
	label: "VirusTotal",
	category: "enrichment",
	description: "",
	inputs: [],
	required_scopes: [],
	output_kind: "generic",
	output_fields: ["data.url"],
	risk: "read",
	taint: "untrusted"
}

/** A read block with an entity, a fixed choice, a pick list and a free-text value. */
const READ_DEF: PlaybookNodeType = {
	type: "event_search",
	label: "Event search",
	category: "enrichment",
	description: "Search events",
	inputs: [
		{ name: "ioc", label: "Indicator", kind: "entity", entity_type: "ip", required: true, help: "The IP to look up" },
		{ name: "window", label: "Time range", kind: "select", required: false, options: ["1h", "24h"] },
		{ name: "event_source", label: "Event source", kind: "literal", required: true, picker: "event_source" },
		{ name: "query", label: "Query", kind: "literal", required: false }
	],
	required_scopes: [],
	output_kind: "generic",
	risk: "read"
}

function shuffleModel() {
	const sources = shuffleSources()
	const action = sources.shuffle?.data?.catalogue?.apps?.[0]?.actions?.find(a => a.name === "get_case")
	if (!action) throw new Error("fixture")
	action.input_schema = {
		type: "object",
		properties: {
			case_id: { type: "string" },
			url: { type: "string" },
			level: { type: "string", enum: ["low", "high"], description: "How bad it is" },
			count: { type: "number", description: "How many to read" }
		},
		required: ["case_id"]
	}
	action.destination_inputs = ["url"]
	return buildCatalog(sources)
}

function shuffleReadDef(opts: { environment?: boolean } = {}): PlaybookNodeType {
	const d = shuffleDefs(opts).find(x => x.type === "shuffle_action_read")
	if (!d) throw new Error("no def")
	return d
}

interface Setup {
	def: PlaybookNodeType
	bindings?: Record<string, PlaybookBinding>
	foreach?: { node: string; path?: string | null } | null
	shuffle?: boolean
	edges?: { id: string; source: string; target: string; branch?: string | null }[]
	/** The input that picks a sub-playbook (isSubplaybookInput), if any. */
	subplaybookInput?: string
	/** A CoPilot Action's parameter rows (selectedActionParams). */
	actionParams?: PlaybookParamRow[]
	/** The Shuffle action the block runs (default get_case). */
	action?: string
}

function bindingValue(b: PlaybookBinding | undefined, kind: string): string {
	if (b && typeof b === "object" && "node" in b) return `__node__:${String(b.node)}`
	if (b && typeof b === "object" && "item" in b) return "__item__"
	if (b && typeof b === "object" && "entity" in b) return String(b.entity)
	if (typeof b === "string") return "__literal__"
	return kind === "entity" ? "ip" : "__literal__"
}

function makeCtx(s: Setup) {
	const vt = { id: "vt", type: "playbook", position: { x: 0, y: 0 }, data: { def: VT_DEF, bindings: {}, params: {}, result: null, name: "vt_1", foreach: null } }
	const base: Record<string, PlaybookBinding> = s.shuffle ? { app_id: "app-thehive", action: s.action ?? "get_case", credential_id: "", arguments: "{}" } : {}
	const bindings: Record<string, PlaybookBinding> = { ...base, ...(s.bindings ?? {}) }
	const selected = ref({
		id: "b1",
		type: "playbook",
		position: { x: 0, y: 0 },
		data: { def: s.def, bindings, params: {}, result: null, name: "", notes: "", foreach: s.foreach ?? null }
	})
	const ctx: Record<string, unknown> = {
		selectedNode: selected,
		selectedId: ref<string | null>("b1"),
		duplicateNode: vi.fn(),
		removeNode: vi.fn(),
		untrustedInputs: () => [],
		promptQuestion: () => "",
		promptOptions: () => [],
		blockNameError: (_n: unknown, v: string) => (v === "bad" ? "That name is taken" : ""),
		setBlockName: vi.fn(),
		useAutoName: vi.fn(),
		setBlockNotes: vi.fn(),
		BLOCK_NOTES_MAX: 500,
		nodes: computed(() => [vt, selected.value]),
		edges: ref([]),
		customerCode: ref(s.shuffle ? CUSTOMER : ""),
		runStatus: ref(null),
		cat: { model: ref(shuffleModel()), shuffleCustomer: ref(s.shuffle ? CUSTOMER : null), load: vi.fn(), blockTrustedPaths: ref(["block_status"]) },
		blockRef: (id: string) => (id === "vt" ? "vt_1" : id),
		currentArtifact: () => "",
		currentAction: () => "",
		selectedActionDesc: () => "",
		selectedActionParams: () => s.actionParams ?? [],
		selectedArtifactParams: () => [],
		onSelectArtifact: vi.fn(),
		onSelectAction: vi.fn(),
		paramValue: () => "",
		setParam: vi.fn(),
		setActionParam: vi.fn(),
		setLiteral: vi.fn(),
		actionsUnavailableText: ref(""),
		actionCatalog: ref([]),
		actionCatalogLoading: ref(false),
		isSubplaybookInput: (_n: unknown, inp: { name: string }) => !!s.subplaybookInput && inp.name === s.subplaybookInput,
		playbookOptionsLoading: ref(false),
		currentSubplaybook: () => "",
		subplaybookOptions: ref([]),
		onSelectSubplaybook: vi.fn(),
		subplaybookLabel: () => "",
		setForeachNode: vi.fn(),
		setForeachPath: vi.fn(),
		foreachText: () => "vt_1:data.list",
		outgoingEdges: () => s.edges ?? [],
		setEdgeBranch: vi.fn(),
		EDGE_BRANCH_OPTIONS: [
			{ label: "Always", value: "__none__" },
			{ label: "If true", value: "true" }
		],
		removeEdgeById: vi.fn(),
		// BindingField's and DatapathPicker's own context
		ENTITY_TYPES: [
			{ key: "ip", label: "IP", placeholder: "ip" },
			{ key: "url", label: "URL", placeholder: "url" }
		],
		entities: {},
		nodeLabels: ref({ vt: "vt_1" }),
		bindingSelectValue: (_n: unknown, name: string) => {
			const inp = selected.value.data.def.inputs.find(i => i.name === name)
			return bindingValue(selected.value.data.bindings[name], inp?.kind ?? "literal")
		},
		bindingOptions: () => [{ key: "__nodes__", children: [{ label: "Output of vt", value: "__node__:vt" }] }],
		onBindSelect: vi.fn(),
		literalValue: () => "",
		nodeRefPath: () => "data.url",
		setNodeRefPath: vi.fn(),
		itemRefPath: () => "ip",
		setItemRefPath: vi.fn()
	}
	return ctx
}

async function render(s: Setup) {
	const w = mount(BlockConfig, { global: { provide: { [BuilderKey]: makeCtx(s) } }, attachTo: document.body })
	mounted.push(w)
	await flushPromises()
	return w
}

/** The accessible name of an element, as the name algorithm resolves it for these controls. */
function accessibleName(el: Element): string {
	const labelledby = el.getAttribute("aria-labelledby")
	if (labelledby) {
		const targets = labelledby
			.split(/\s+/)
			.filter(Boolean)
			.map(id => document.getElementById(id))
		// a reference that resolves to nothing is a broken name, never a partial one
		if (targets.includes(null)) return ""
		return targets
			.map(t => (t?.textContent ?? "").replace(/\s+/g, " ").trim())
			.filter(Boolean)
			.join(" ")
	}
	const label = el.getAttribute("aria-label")
	if (label?.trim()) return label.trim()
	if (el.id) {
		const forLabel = Array.from(document.querySelectorAll("label")).find(l => l.htmlFor === el.id)
		if (forLabel) return (forLabel.textContent ?? "").trim()
	}
	const wrap = el.closest("label")
	if (wrap) return (wrap.textContent ?? "").trim()
	if (el.tagName === "BUTTON") return (el.textContent ?? "").replace(/\s+/g, " ").trim()
	return ""
}

/** The panel's root element. */
function panel(w: VueWrapper): Element {
	return w.find(".rb-config").element
}

/** The controls a keyboard or screen-reader user meets in the panel. */
function controls(w: VueWrapper): Element[] {
	const root = w.find(".rb-config").element
	return Array.from(root.querySelectorAll("input, textarea, button, select, [role=combobox], [role=group], [tabindex='0']")).filter(
		el => el.getAttribute("type") !== "hidden" && el.getAttribute("tabindex") !== "-1" && el.getAttribute("aria-hidden") !== "true"
	)
}

/** Every IDREF (aria-labelledby, aria-describedby, label for) under `root` that doesn't resolve to exactly one element. */
function brokenRefs(root: Element): string[] {
	const holders = [root, ...Array.from(root.querySelectorAll("[aria-labelledby], [aria-describedby], label[for]"))]
	return holders.flatMap(el =>
		[
			...(el.getAttribute("aria-labelledby") ?? "").split(/\s+/),
			...(el.getAttribute("aria-describedby") ?? "").split(/\s+/),
			el.tagName === "LABEL" ? (el.getAttribute("for") ?? "") : ""
		]
			.filter(Boolean)
			.filter(id => document.querySelectorAll(`[id="${id}"]`).length !== 1)
	)
}

function expectAllNamed(w: VueWrapper) {
	const unnamed = controls(w)
		.filter(el => accessibleName(el) === "")
		.map(el => el.outerHTML.slice(0, 160))
	expect(unnamed).toEqual([])
	expect(brokenRefs(panel(w))).toEqual([])
}

/** Every control in the field whose visible label is `label`. */
function field(w: VueWrapper, label: string): Element {
	const f = Array.from(panel(w).querySelectorAll(".rb-bf")).find(x => x.querySelector(".rb-bf-name")?.textContent?.trim() === label)
	if (!f) throw new Error(`no field ${label}`)
	return f
}

function described(el: Element): string {
	return (el.getAttribute("aria-describedby") ?? "")
		.split(/\s+/)
		.filter(Boolean)
		.map(id => (document.getElementById(id)?.textContent ?? "").trim())
		.join(" | ")
}

/** Open the Advanced disclosure at the end of the block's settings. */
async function openAdvanced(w: VueWrapper) {
	const head = w.find("[data-test=cfg-disc-advanced]")
	if (head.attributes("aria-expanded") !== "true") await head.trigger("click")
	await flushPromises()
}

/** Open the header's "more" menu (rename, notes, block id): a popover, teleported to the body. */
async function openMore(w: VueWrapper): Promise<Element> {
	await w.find("[data-test=cfg-more]").trigger("click")
	await flushPromises()
	const panels = document.body.querySelectorAll("[data-test=cfg-more-panel]")
	const panel = panels[panels.length - 1]
	if (!panel) throw new Error("the more menu did not open")
	return panel
}

describe("block configuration fields have accessible names (RB-33)", () => {
	it("names a read block's entity select, fixed choice, pick list and value box by their labels", async () => {
		const w = await render({ def: READ_DEF })
		expectAllNamed(w)

		const ioc = field(w, "Indicator")
		const group = ioc.querySelector("[role=group]")
		expect(group && accessibleName(group)).toBe("Indicator value source")
		const iocSelect = ioc.querySelector(SELECT_FOCUS_SELECTOR)
		expect(iocSelect?.getAttribute("role")).toBe("combobox")
		expect(iocSelect && accessibleName(iocSelect)).toBe("Indicator")
		expect(iocSelect && described(iocSelect)).toContain("The IP to look up")
		// Required / Optional is read with the control, as it is shown beside the label
		expect(iocSelect && described(iocSelect)).toContain("Required")

		const windowSelect = field(w, "Time range").querySelector(SELECT_FOCUS_SELECTOR)
		expect(windowSelect && accessibleName(windowSelect)).toBe("Time range")

		const source = field(w, "Event source")
		const sourceCombo = source.querySelector(SELECT_FOCUS_SELECTOR)
		expect(sourceCombo && accessibleName(sourceCombo)).toBe("Event source")
		// no customer yet: the picker's note describes it
		const note = source.querySelector("[data-test='bf-picker-note']")
		expect(note).not.toBeNull()
		expect(sourceCombo?.getAttribute("aria-describedby")?.split(" ")).toContain(note?.id)
		const sourceInput = source.querySelector("input")
		expect(sourceInput).not.toBeNull()
		expect(sourceInput && accessibleName(sourceInput)).toBe("Event source")

		const query = field(w, "Query").querySelector("textarea")
		expect(query && accessibleName(query)).toBe("Query")
		expect(query && described(query)).toBe("Optional")
	})

	it("names a Decision's value, condition and compare boxes, each source switch by its own label", async () => {
		const w = await render({ def: DECISION, bindings: { compare: "x" } })
		expectAllNamed(w)
		const groups = Array.from(panel(w).querySelectorAll(".rb-bf-source")).map(g => accessibleName(g))
		expect(groups).toEqual(["Value value source", "Compare to value source"])
		const condition = field(w, "Condition").querySelector(SELECT_FOCUS_SELECTOR)
		expect(condition && accessibleName(condition)).toBe("Condition")
		const compare = field(w, "Compare to").querySelector("textarea")
		expect(compare && accessibleName(compare)).toBe("Compare to")
	})

	it("names a Format block's value slots 'Slot N'", async () => {
		const w = await render({ def: FORMAT, bindings: { template: "{{1}}", value1: "typed" } })
		expectAllNamed(w)
		const slot = field(w, "{{1}}")
		const box = slot.querySelector("textarea")
		expect(box && accessibleName(box)).toBe("Slot 1 {{1}}")
		const group = slot.querySelector("[role=group]")
		expect(group && accessibleName(group)).toBe("Slot 1 {{1}} value source")
		const slot3 = field(w, "{{3}}").querySelector(SELECT_FOCUS_SELECTOR)
		expect(slot3 && accessibleName(slot3)).toBe("Slot 3 {{3}}")
		// the row word is never shown: it sits outside the visible label, hidden
		expect(slot.querySelector(".rb-bf-name")?.textContent?.trim()).toBe("{{1}}")
	})

	it("names a Shuffle action's arguments 'Argument <name>', its enum select described by its description", async () => {
		const w = await render({ def: shuffleReadDef(), shuffle: true, bindings: { "arg.url": { node: "vt", path: "data.url" } } })
		expectAllNamed(w)
		const row = (name: string) => {
			const r = Array.from(panel(w).querySelectorAll(".rb-param")).find(x => x.querySelector(".rb-param-name")?.textContent?.trim() === name)
			if (!r) throw new Error(`no row ${name}`)
			return r
		}
		// url, bound on its own: its BindingField starts with the row word
		const url = row("url")
		const urlGroup = url.querySelector("[role=group]")
		expect(urlGroup && accessibleName(urlGroup)).toBe("Argument url value source")
		const pick = url.querySelector(".rb-bf-pick")
		expect(pick && accessibleName(pick)).toBe("Change datapath Argument url")
		const unbind = Array.from(url.querySelectorAll("button")).find(b => b.textContent?.includes("Type the value instead"))
		expect(unbind && accessibleName(unbind)).toBe("Type the value instead Argument url")

		// case_id, typed into the JSON literal
		const caseBox = row("case_id").querySelector("textarea")
		expect(caseBox && accessibleName(caseBox)).toBe("Argument case_id")
		const bind = Array.from(row("case_id").querySelectorAll("button")).find(b => b.textContent?.includes("Bind to a run input"))
		expect(bind && accessibleName(bind)).toBe("Bind to a run input or block output Argument case_id")

		// level: a fixed list of values, its description and default read with it
		const level = row("level")
		const combo = level.querySelector(SELECT_FOCUS_SELECTOR)
		expect(combo?.getAttribute("role")).toBe("combobox")
		expect(combo && accessibleName(combo)).toBe("Argument level")
		expect(combo && described(combo)).toContain("How bad it is")

		// the datapath picker names the input it binds
		await url.querySelector<HTMLButtonElement>(".rb-bf-pick")?.click()
		await flushPromises()
		const dialog = w.find(".rb-dp")
		expect(dialog.exists()).toBe(true)
		expect(dialog.attributes("role")).toBe("dialog")
		expect(dialog.attributes("aria-label")).toBe("Choose a datapath for Argument url")
		// it opens on the bound block's fields: each leaf's actions are a group named by its datapath
		expectAllNamed(w)
		const leafGroups = dialog.findAll(".rb-dp-leaf .rb-dp-leaf-actions")
		expect(leafGroups.map(g => g.attributes("role"))).toContain("group")
		expect(leafGroups.map(g => accessibleName(g.element))).toContain("vt_1:data.url")
		const custom = dialog.findAll("button").find(b => b.text() === "Use")
		expect(custom && accessibleName(custom.element)).toBe("Use this custom path")
		// back to the sources: the list is named by the picker's title
		await dialog.find(".rb-dp-back").trigger("click")
		await flushPromises()
		const listbox = w.find(".rb-dp [role=listbox]")
		expect(listbox.exists()).toBe(true)
		expect(accessibleName(listbox.element)).toBe("Choose a datapath")
		expectAllNamed(w)
	})

	it("names a for-each block's current-item field '<label> item field'", async () => {
		const w = await render({ def: READ_DEF, bindings: { ioc: { item: "ip" } }, foreach: { node: "vt", path: "data.list" } })
		expectAllNamed(w)
		const item = field(w, "Indicator").querySelector("input")
		expect(item && accessibleName(item)).toBe("Indicator item field")
		expect(item && described(item)).toContain("The IP to look up")
	})

	it("names the more menu's Name and Note by their labels, the Name's error tied to it, and its own controls", async () => {
		const w = await render({ def: READ_DEF })
		const more = w.find("[data-test=cfg-more]")
		expect(accessibleName(more.element)).toBe("Rename, notes, block id")
		const panel = await openMore(w)
		expect(more.attributes("aria-expanded")).toBe("true")
		expectAllNamed(w)
		// every control of the menu is named, and its references resolve
		const inMenu = Array.from(panel.querySelectorAll("input, textarea, button"))
		expect(inMenu.filter(el => accessibleName(el) === "").map(el => el.outerHTML.slice(0, 160))).toEqual([])
		expect(brokenRefs(panel)).toEqual([])
		const name = new DOMWrapper(panel).findAll("input").find(i => accessibleName(i.element) === "Name")
		expect(name).toBeTruthy()
		const note = new DOMWrapper(panel).findAll("textarea").find(t => accessibleName(t.element) === "Note")
		expect(note).toBeTruthy()
		expect(name?.attributes("aria-invalid")).toBeUndefined()
		await name?.setValue("bad")
		await nextTick()
		expect(name?.attributes("aria-invalid")).toBe("true")
		expect(name && described(name.element)).toBe("That name is taken")
	})

	it("names each connection's branch select and delete button by its target", async () => {
		const w = await render({ def: DECISION, edges: [{ id: "e1", source: "b1", target: "vt", branch: null }] })
		await openAdvanced(w)
		expectAllNamed(w)
		const combo = w.find(`.rb-conn-row ${SELECT_FOCUS_SELECTOR}`)
		expect(combo.exists()).toBe(true)
		expect(accessibleName(combo.element)).toBe("Branch of the connection → vt_1")
		const del = w.find(".rb-conn-row button")
		expect(accessibleName(del.element)).toBe("Delete connection to vt_1")
	})

	it("keeps ids unique across two panels in one app, every reference resolving to exactly one element", async () => {
		const ctxA = makeCtx({ def: shuffleReadDef(), shuffle: true, bindings: { "arg.url": { node: "vt", path: "data.url" } } })
		const ctxB = makeCtx({ def: FORMAT, bindings: { template: "{{1}}", value1: "typed" } })
		const ProvideA = defineComponent({
			provide: { [BuilderKey]: ctxA },
			setup: () => () => h(BlockConfig)
		})
		const ProvideB = defineComponent({
			provide: { [BuilderKey]: ctxB },
			setup: () => () => h(BlockConfig)
		})
		const w = mount(defineComponent({ setup: () => () => h("div", [h(ProvideA), h(ProvideB)]) }), { attachTo: document.body })
		mounted.push(w)
		await flushPromises()
		expect(w.findAll(".rb-config")).toHaveLength(2)

		const ids = Array.from(document.querySelectorAll("[id^='rb-']")).map(el => el.id)
		expect(ids.length).toBeGreaterThan(10)
		expect(new Set(ids).size).toBe(ids.length)

		const refs = Array.from(document.querySelectorAll("[aria-labelledby], [aria-describedby], label[for]")).flatMap(el => [
			...(el.getAttribute("aria-labelledby") ?? "").split(/\s+/),
			...(el.getAttribute("aria-describedby") ?? "").split(/\s+/),
			el.getAttribute("for") ?? ""
		])
		const rbRefs = refs.filter(id => id.startsWith("rb-"))
		expect(rbRefs.length).toBeGreaterThan(10)
		for (const id of rbRefs) expect(document.querySelectorAll(`[id="${id}"]`).length, id).toBe(1)
	})
})

const COPILOT_ACTION_DEF: PlaybookNodeType = {
	type: "copilot_action",
	label: "CoPilot Action",
	category: "action",
	description: "",
	inputs: [],
	required_scopes: [],
	output_kind: "result",
	risk: "read"
}

const SUBPLAYBOOK_DEF: PlaybookNodeType = {
	type: "subplaybook",
	label: "Sub-playbook",
	category: "logic",
	description: "",
	inputs: [{ name: "playbook_id", label: "Playbook", kind: "literal", required: true, help: "The playbook to run here" }],
	required_scopes: [],
	output_kind: "result",
	risk: "read"
}

describe("repeated and less common Configure rows are named by their row (RB-33 review)", () => {
	it("names each optional default by its slot, so two optional bindings of one block never read alike", async () => {
		const def: PlaybookNodeType = { ...FORMAT, inputs: FORMAT.inputs.map(i => ({ ...i, optional_allowed: true })) }
		const w = await render({
			def,
			bindings: {
				template: "{{1}} {{2}}",
				value1: { node: "vt", path: "data.url", optional: true, default: "a" },
				value2: { node: "vt", path: "data.url", optional: true, default: "" }
			}
		})
		expectAllNamed(w)
		const boxes = w.findAll("[data-test='optional-default'] input")
		expect(boxes.map(b => accessibleName(b.element))).toEqual(["If it didn't run: Slot 1 {{1}}", "If it didn't run: Slot 2 {{2}}"])
		expect(described(boxes[0].element)).toBe("1 / 1,000")
		const switches = w.findAll("[data-test='optional-switch']")
		expect(switches.map(x => x.attributes("aria-label"))).toEqual([`${OPTIONAL_SWITCH_LABEL}: Slot 1 {{1}}`, `${OPTIONAL_SWITCH_LABEL}: Slot 2 {{2}}`])
	})

	it("shows and names a label holding a bidi override with its marker, on the label and every control of the row", async () => {
		const def: PlaybookNodeType = { ...FORMAT, inputs: FORMAT.inputs.map(i => (i.name === "value1" ? { ...i, label: "url\u202Eexe" } : i)) }
		const w = await render({ def, bindings: { template: "{{1}}", value1: "typed" } })
		expectAllNamed(w)
		const f = field(w, "url⟨U+202E⟩exe")
		const box = f.querySelector("textarea")
		expect(box && accessibleName(box)).toBe("Slot 1 url⟨U+202E⟩exe")
		expect(box && accessibleName(box)).not.toContain("\u202E")
	})

	it("names a bool parameter's group 'Parameter <name>', described by its required word, description, default and state", async () => {
		const w = await render({
			def: COPILOT_ACTION_DEF,
			actionParams: [{ name: "isolate", label: "isolate", type: "bool", required: true, description: "Cut the host off", default: "Y" }]
		})
		expectAllNamed(w)
		const group = w.find(".rb-boolp-seg")
		expect(group.attributes("role")).toBe("group")
		expect(accessibleName(group.element)).toBe("Parameter isolate")
		const text = described(group.element)
		expect(text).toContain("Required")
		expect(text).toContain("Cut the host off")
		expect(text).toContain("Default: Y")
		expect(text).toContain(w.find(".rb-boolp-state").text())
	})

	it("names a Shuffle action's number argument, its runner and an argument it no longer lists", async () => {
		const w = await render({ def: shuffleReadDef({ environment: true }), shuffle: true, bindings: { arguments: "{\"stale\":\"x\",\"count\":\"3\"}" } })
		expectAllNamed(w)
		const runner = w.find(`[data-test='shuffle-runner'] ${SELECT_FOCUS_SELECTOR}`)
		expect(runner.exists()).toBe(true)
		expect(accessibleName(runner.element)).toBe("Runner")
		const count = Array.from(panel(w).querySelectorAll(".rb-param")).find(r => r.querySelector(".rb-param-name")?.textContent?.trim() === "count")
		const countBox = count?.querySelector("input")
		expect(countBox && accessibleName(countBox)).toBe("Argument count")
		expect(countBox && described(countBox)).toContain("How many to read")
		const remove = w.find("[data-test='shuffle-extra-arg'] button")
		expect(accessibleName(remove.element)).toBe("Remove Argument stale")
	})

	it("names the raw credential id of an action the catalogue doesn't know by its label, its help tied to it", async () => {
		const w = await render({ def: shuffleReadDef(), shuffle: true, action: "no_such_action" })
		expectAllNamed(w)
		const raw = w.find("[data-test='shuffle-credential-raw']")
		expect(raw.exists()).toBe(true)
		const input = raw.find("input")
		expect(accessibleName(input.element)).toBe(raw.find("label").text())
		expect(described(input.element)).not.toBe("")
	})

	it("names the sub-playbook select by its label, its help tied to it", async () => {
		const w = await render({ def: SUBPLAYBOOK_DEF, subplaybookInput: "playbook_id" })
		expectAllNamed(w)
		const combo = w.find(`.rb-field ${SELECT_FOCUS_SELECTOR}`)
		expect(combo.attributes("role")).toBe("combobox")
		expect(accessibleName(combo.element)).toBe("Playbook")
		expect(described(combo.element)).toBe("The playbook to run here")
		const label = w.findAll(".rb-field label").find(l => l.text() === "Playbook")
		expect(label?.attributes("for")).toBeTruthy()
	})
})

describe("vSelectLabel describedby (RB-33)", () => {
	it("sets aria-describedby on the focusable element and removes it once absent", async () => {
		const describedby = ref<string | undefined>("help-1")
		const Host = defineComponent({
			directives: { selectLabel: vSelectLabel },
			setup: () => () =>
				withDirectives(h("div", { class: "host" }, [h("div", { class: "n-base-selection-label", tabindex: 0 })]), [
					[vSelectLabel, { labelledby: "lbl-1", describedby: describedby.value, expanded: false }]
				])
		})
		const w = mount(Host, { attachTo: document.body })
		mounted.push(w)
		const target = w.find(SELECT_FOCUS_SELECTOR)
		expect(target.attributes("aria-labelledby")).toBe("lbl-1")
		expect(target.attributes("aria-describedby")).toBe("help-1")
		describedby.value = undefined
		await nextTick()
		expect(target.attributes("aria-describedby")).toBeUndefined()
	})
})

describe("fieldNamePrefix and idList (RB-33)", () => {
	it("names a Format block's value slots and nothing else", () => {
		expect(fieldNamePrefix("format", "value3")).toBe("Slot 3")
		expect(fieldNamePrefix("format", "value1")).toBe("Slot 1")
		expect(fieldNamePrefix("format", "template")).toBeNull()
		expect(fieldNamePrefix("format", "value0")).toBeNull()
		expect(fieldNamePrefix("decision", "value1")).toBeNull()
	})

	it("joins only the non-empty ids, undefined when none is left", () => {
		expect(idList("a", null, undefined, false, "", "b")).toBe("a b")
		expect(idList(null, undefined, false, "")).toBeUndefined()
		expect(idList()).toBeUndefined()
	})
})
