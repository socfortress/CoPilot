import type { CatalogEntry, CatalogModel } from "../catalog"
/**
 * RB-17D: the builder reads the server's own taint fields (/node-types `refuses_untrusted_kind`,
 * `refuses_untrusted_prefix`, `refuses_untrusted_destinations`; the catalogue's per-action `destination_inputs`) and
 * keeps its mirrors only for an older backend, pinned to domain/taint.py. While building, BindingField warns on fetched
 * data bound to a destination `arg.<name>` of a read or write Shuffle block, in the engine's own words.
 */
import type { GraphNodeLike } from "../datapaths"
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeInputDef, PlaybookNodeType } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { buildActionDoc, REFUSES_UNTRUSTED_PREFIXES } from "../actionDoc"
import BindingField from "../BindingField.vue"
import { buildCatalog } from "../catalog"
import { DESTINATION_UNTRUSTED_WHY, destinationRefusalText, refusedDatastore, refusedDestination, refusedFileId, refusedUntrusted } from "../datapaths"
import { fixtureSources, loaded } from "./fixtures/catalogSources"
import { nodeTypesD13 } from "./fixtures/d13"
import { CUSTOMER, READ_KEY, shuffleSources } from "./fixtures/shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")
const TAINT_PY = readFileSync(join(BACKEND, "domain/taint.py"), "utf8").replace(/\r\n/g, "\n")
const EXECUTOR_PY = readFileSync(join(BACKEND, "services/executor.py"), "utf8").replace(/\r\n/g, "\n")

function gnode(
	id: string,
	type: string,
	opts: {
		taint?: string
		inputs?: Partial<PlaybookNodeInputDef>[]
		bindings?: Record<string, PlaybookBinding>
		prefix?: string | null
		destinations?: boolean
	} = {}
): GraphNodeLike {
	const def: GraphNodeLike["data"]["def"] = {
		type,
		taint: opts.taint,
		inputs: (opts.inputs ?? []).map(i => ({ label: "", kind: "literal" as const, required: false, name: "", ...i })),
		...(opts.prefix !== undefined ? { refuses_untrusted_prefix: opts.prefix } : {}),
		...(opts.destinations !== undefined ? { refuses_untrusted_destinations: opts.destinations } : {})
	}
	return { id, data: { def, bindings: opts.bindings ?? {}, foreach: null } }
}

const VT = gnode("vt", "virustotal_ioc", { taint: "untrusted" })
const labelOf = (id: string) => (id === "vt" ? "virustotal_reputation_1" : id)
const fromVt = { node: "vt", path: "data.url" }

describe("the command warning reads the server's fields (RB-17D)", () => {
	it("refuses_untrusted_kind 'command' warns; a datastore kind never shows under the command heading", () => {
		const n = gnode("c", "velociraptor_command", {
			inputs: [
				{ name: "command", refuses_untrusted: true, refuses_untrusted_kind: "command" },
				{ name: "hostname", refuses_untrusted: false, refuses_untrusted_kind: "datastore_id" }
			],
			bindings: { command: fromVt, hostname: fromVt }
		})
		expect(refusedUntrusted(n, [n, VT], labelOf).map(r => r.input)).toEqual(["command"])
	})

	it("kind null is not refused even when the mirror lists the input", () => {
		const n = gnode("c", "velociraptor_command", { inputs: [{ name: "command", refuses_untrusted_kind: null }], bindings: { command: fromVt } })
		expect(refusedUntrusted(n, [n, VT], labelOf)).toEqual([])
	})

	it("without the server's fields, the mirror decides (an older backend)", () => {
		const n = gnode("c", "velociraptor_command", { inputs: [{ name: "command" }], bindings: { command: fromVt } })
		expect(refusedUntrusted(n, [n, VT], labelOf).map(r => r.input)).toEqual(["command"])
	})

	it("uses the server's prefix: null switches the mirror's off, a custom one is honoured", () => {
		const bindings = { "arg.body": fromVt, "x.body": fromVt }
		const mirror = gnode("s", "shuffle_action_change", { bindings })
		expect(refusedUntrusted(mirror, [mirror, VT], labelOf).map(r => r.input)).toEqual(["arg.body"])
		const off = gnode("s", "shuffle_action_change", { bindings, prefix: null })
		expect(refusedUntrusted(off, [off, VT], labelOf)).toEqual([])
		const custom = gnode("s", "shuffle_action_change", { bindings, prefix: "x." })
		expect(refusedUntrusted(custom, [custom, VT], labelOf).map(r => r.input)).toEqual(["x.body"])
	})

	it("refusedDatastore and refusedFileId read the kinds when the server sends them", () => {
		const ds = gnode("d", "shuffle_datastore_read", {
			inputs: [
				{ name: "key", refuses_untrusted_kind: "datastore_id" },
				{ name: "category", refuses_untrusted_kind: null },
				{ name: "mode", refuses_untrusted_kind: null }
			],
			bindings: { key: fromVt, category: fromVt }
		})
		expect(refusedDatastore(ds, [ds, VT], labelOf).map(r => r.input)).toEqual(["key"])
		expect(refusedFileId(ds, [ds, VT], labelOf)).toEqual([])
		const file = gnode("f", "some_new_file_block", { inputs: [{ name: "fid", refuses_untrusted_kind: "file_id" }], bindings: { fid: fromVt } })
		expect(refusedFileId(file, [file, VT], labelOf).map(r => r.input)).toEqual(["fid"])
		// without kinds the mirror still answers for the datastore blocks
		const old = gnode("d", "shuffle_datastore_read", { inputs: [{ name: "key" }, { name: "category" }], bindings: { key: fromVt, category: fromVt } })
		expect(refusedDatastore(old, [old, VT], labelOf).map(r => r.input).sort()).toEqual(["category", "key"])
	})
})

describe("refusedDestination (RB-17D)", () => {
	function read(bindings: Record<string, PlaybookBinding>, destinations = true) {
		return gnode("r", "shuffle_action_read", { bindings, destinations })
	}
	it("flags only arg.<name> for a destination input, only from untrusted data, only when the type judges destinations", () => {
		const n = read({ "arg.url": fromVt, "arg.title": fromVt })
		expect(refusedDestination(n, [n, VT], labelOf, [], ["url"]).map(r => r.input)).toEqual(["arg.url"])
		expect(refusedDestination(n, [n, VT], labelOf, [], [])).toEqual([])
		const off = read({ "arg.url": fromVt }, false)
		expect(refusedDestination(off, [off, VT], labelOf, [], ["url"])).toEqual([])
		for (const trusted of ["https://x" as PlaybookBinding, { entity: "url" } as PlaybookBinding]) {
			const t = read({ "arg.url": trusted })
			expect(refusedDestination(t, [t, VT], labelOf, [], ["url"])).toEqual([])
		}
		// a Decision's result is trusted whatever it read
		const dec = gnode("dec", "decision", { taint: "propagate", bindings: { value: fromVt } })
		dec.data.def.trusted_paths = ["result"]
		const viaDecision = read({ "arg.url": { node: "dec", path: "result" } })
		expect(refusedDestination(viaDecision, [viaDecision, VT, dec], labelOf, [], ["url"])).toEqual([])
	})
})

describe("actionDoc's refusing inputs read the server's kind (RB-17D)", () => {
	function model(edit: (types: PlaybookNodeType[]) => void): CatalogModel {
		const nt = nodeTypesD13()
		edit(nt.node_types)
		return buildCatalog(fixtureSources({ nodeTypes: loaded(nt) }))
	}
	function entry(m: CatalogModel, key: string): CatalogEntry {
		const e = m.byKey.get(key)
		if (!e) throw new Error(`no entry ${key}`)
		return e
	}
	function inputOf(types: PlaybookNodeType[], type: string, name: string): PlaybookNodeInputDef {
		const i = types.find(t => t.type === type)?.inputs.find(x => x.name === name)
		if (!i) throw new Error(`no ${type}.${name}`)
		return i
	}
	const ACTION = "copilot-actions:WINDOWS-FIREWALL-IP-BLOCK-COPILOT-ACTION"

	it("a non-command kind with refuses_untrusted false is still listed as refusing (the latent bug)", () => {
		const m = model(t => {
			Object.assign(inputOf(t, "copilot_action", "hostname"), { refuses_untrusted: false, refuses_untrusted_kind: "datastore_id" })
		})
		const e = entry(m, ACTION)
		const d = buildActionDoc(e, m.apps.find(a => a.id === e.appId) ?? null)
		expect(d.inputs.find(i => i.name === "hostname")?.refusesUntrusted).toBe(true)
	})

	it("kind null is not refusing, even for an input the mirror lists; absent falls back to the mirror", () => {
		const m = model(t => {
			Object.assign(inputOf(t, "copilot_action", "parameters"), { refuses_untrusted: false, refuses_untrusted_kind: null })
		})
		const e = entry(m, ACTION)
		const d = buildActionDoc(e, m.apps.find(a => a.id === e.appId) ?? null)
		expect(d.inputs.find(i => i.name === "parameters")?.refusesUntrusted).toBe(false)
		const m2 = model(() => {})
		const e2 = entry(m2, ACTION)
		expect(buildActionDoc(e2, m2.apps.find(a => a.id === e2.appId) ?? null).inputs.find(i => i.name === "parameters")?.refusesUntrusted).toBe(true)
	})
})

describe("drift against the backend (RB-17D)", () => {
	it("rEFUSES_UNTRUSTED_PREFIXES equals domain/taint.py COMMAND_FREE_TEXT_PREFIXES", () => {
		const block = /^COMMAND_FREE_TEXT_PREFIXES[^=]*=\s*\{([\s\S]*?)\n\}/m.exec(TAINT_PY)?.[1] ?? ""
		const parsed: Record<string, string> = {}
		for (const m of block.matchAll(/"(\w+)":\s*"([^"]*)"/g)) parsed[m[1]] = m[2]
		expect(Object.keys(parsed).length).toBeGreaterThan(0)
		expect(parsed).toEqual(REFUSES_UNTRUSTED_PREFIXES)
	})

	it("the refusal text is executor.py's inline refusal, verbatim", () => {
		const m = /f"(Refused for safety: untrusted data from an upstream block reaches this block's )"\s*f"(free-text input \(\{names\}\)\. Bind it to a literal or an alert entity, not to fetched )"\s*f"(data \(intel, events, comments, collections\)\.)"/.exec(
			EXECUTOR_PY
		)
		expect(m).not.toBeNull()
		const joined = `${m?.[1]}${m?.[2]}${m?.[3]}`.replace("{names}", "arg.url")
		expect(destinationRefusalText("arg.url")).toBe(joined)
	})

	it("the why-sentence is taint.py's own (its comment on COMMAND_FREE_TEXT_ARG_RULE)", () => {
		const prose = TAINT_PY.replace(/\n#: /g, " ")
		expect(prose).toContain("would let whoever wrote it pick the destination of the customer's Shuffle runner")
		expect(DESTINATION_UNTRUSTED_WHY).toContain("would let whoever wrote it pick the destination of the customer's Shuffle runner")
	})
})

describe("the catalogue carries destination_inputs (RB-17D)", () => {
	it("keeps the action's string names, [] when absent", () => {
		const sources = shuffleSources()
		const app = sources.shuffle?.data?.catalogue?.apps?.[0]
		const action = app?.actions?.find(a => a.name === "get_case")
		if (!action) throw new Error("fixture")
		action.destination_inputs = ["url", 1 as never, "to"]
		const m = buildCatalog(sources)
		expect(m.byKey.get(READ_KEY)?.meta.shuffle?.destinationInputs).toEqual(["url", "to"])
		const plain = buildCatalog(shuffleSources())
		expect(plain.byKey.get(READ_KEY)?.meta.shuffle?.destinationInputs).toEqual([])
		expect(plain.byKey.get(READ_KEY)?.meta.shuffle?.customer).toBe(CUSTOMER)
	})
})

describe("bindingField's destination warning while building (RB-17D)", () => {
	const VT_DEF: PlaybookNodeType = {
		type: "virustotal_ioc",
		label: "VirusTotal",
		category: "enrichment",
		description: "",
		inputs: [],
		required_scopes: [],
		output_kind: "generic",
		risk: "read",
		taint: "untrusted"
	}
	function readDef(destinations = true): PlaybookNodeType {
		return {
			type: "shuffle_action_read",
			label: "Shuffle action (read-only)",
			category: "enrichment",
			description: "",
			inputs: [],
			required_scopes: [],
			output_kind: "generic",
			risk: "read",
			taint: "untrusted",
			refuses_untrusted_destinations: destinations
		}
	}
	function bnode(id: string, def: PlaybookNodeType, bindings: Record<string, PlaybookBinding> = {}): BuilderNode {
		return { id, type: "playbook", position: { x: 0, y: 0 }, data: { def, bindings, result: null, params: {}, foreach: null } }
	}
	function render(binding: PlaybookBinding, destinationInputs: string[], destinations = true) {
		const vt = bnode("vt", VT_DEF)
		const sh = bnode("sh", readDef(destinations), { "arg.url": binding })
		const ctx = {
			ENTITY_TYPES: [{ key: "url", label: "URL", placeholder: "url" }],
			entities: {},
			nodeLabels: ref({ vt: "<i>virustotal_reputation_1</i>" }),
			bindingSelectValue: (_n: BuilderNode, name: string) => {
				const b = sh.data.bindings[name]
				return b && typeof b === "object" && "node" in b ? `__node__:${b.node}` : "__literal__"
			},
			bindingOptions: () => [{ key: "__nodes__", children: [{ label: "Output of vt", value: "__node__:vt" }] }],
			onBindSelect: vi.fn(),
			literalValue: () => "",
			setLiteral: vi.fn(),
			nodeRefPath: () => "data.url",
			setNodeRefPath: vi.fn(),
			itemRefPath: () => "",
			setItemRefPath: vi.fn(),
			nodes: ref([vt, sh]),
			blockRef: (id: string) => (id === "vt" ? "<i>virustotal_reputation_1</i>" : id),
			cat: { blockTrustedPaths: ref(["block_status"]) }
		}
		const input: PlaybookNodeInputDef = { name: "arg.url", label: "url", kind: "literal", required: false }
		return mount(BindingField, { props: { input, node: sh, pickers: null, destinationInputs }, global: { provide: { [BuilderKey]: ctx } } })
	}

	it("warns in the engine's words, naming the origin as text", () => {
		const w = render({ node: "vt", path: "data.url" }, ["url"])
		const warn = w.find('[data-test="bf-destination-refusal"]')
		expect(warn.attributes("role")).toBe("alert")
		expect(warn.text()).toContain(DESTINATION_UNTRUSTED_WHY)
		expect(warn.text()).toContain(destinationRefusalText("arg.url"))
		expect(warn.text()).toContain("<i>virustotal_reputation_1</i>")
		expect(warn.find("i").exists()).toBe(false)
		w.unmount()
	})

	it("says nothing for a non-destination input, a typed value, or a type that doesn't judge destinations", () => {
		for (const w of [
			render({ node: "vt", path: "data.url" }, []),
			render("https://example.test", ["url"]),
			render({ node: "vt", path: "data.url" }, ["url"], false)
		]) {
			expect(w.find('[data-test="bf-destination-refusal"]').exists()).toBe(false)
			w.unmount()
		}
	})
})
