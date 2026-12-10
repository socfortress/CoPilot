/**
 * SB-26B (owner option B): "Read a Shuffle file" may take its file id straight from a Shuffle action or workflow-run
 * block of the same playbook; every other fetched source is still refused with the server's FILE_UNTRUSTED_ID. The
 * builder mirrors domain/taint.py file_id_source (a NodeRef, no for-each on either side, not block_error, nothing
 * fetched in the Shuffle block itself), the picker tags an allowed Shuffle block, the source hint says so, and the
 * result names the block that gave the id ("File id from: <block name>", a failed read included), as text only.
 */
import type { GraphNodeLike } from "../datapaths"
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeType, PlaybookTaint } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DatapathPicker from "../DatapathPicker.vue"
import { FILE_ID_SHUFFLE_SOURCES, fileIdShuffleSource, refusedFileId, refusedFileShuffleSources, shuffleFileSourceOk } from "../datapaths"
import { SHUFFLE_ACTION_TYPE, SHUFFLE_RISKS, SHUFFLE_WORKFLOW_GENERIC, SHUFFLE_WORKFLOW_TYPE } from "../shuffle"
import ShuffleFileResult from "../ShuffleFileResult.vue"
import {
	FILE_FROM_SHUFFLE_TAG,
	FILE_FROM_SHUFFLE_TITLE,
	FILE_ID_FROM_LABEL,
	FILE_ID_FROM_MAX,
	FILE_SHUFFLE_SOURCE_FED,
	FILE_SOURCE_HINT,
	FILE_UNTRUSTED_ID,
	fileIdFromOf,
	fileResultView,
	REFUSES_UNTRUSTED_FILE
} from "../shuffleFiles"
import { FILE_A, fileReadDef, notFoundResult, textResult } from "./fixtures/shuffleFiles"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../clipboard", () => ({ writeClipboard: vi.fn(async () => true) }))

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")
const SHUFFLE_PY = readFileSync(join(BACKEND, "domain/shuffle.py"), "utf8").replace(/\r\n/g, "\n")
const TAINT_PY = readFileSync(join(BACKEND, "domain/taint.py"), "utf8").replace(/\r\n/g, "\n")
const NODES_PY = readFileSync(join(BACKEND, "domain/nodes.py"), "utf8").replace(/\r\n/g, "\n")
const OUTPUTS_PY = readFileSync(join(BACKEND, "domain/outputs.py"), "utf8").replace(/\r\n/g, "\n")

/** The joined Python string literals of `NAME = (...)` in shuffle.py. */
function pyText(name: string): string {
	const m = new RegExp(`^${name}\\s*=\\s*\\(\\n([\\s\\S]*?)\\n\\)`, "m").exec(SHUFFLE_PY)
	if (!m) throw new Error(`${name} not found`)
	return [...m[1].matchAll(/"((?:[^"\\]|\\.)*)"/g)].map(x => x[1].replace(/\\(.)/g, "$1")).join("")
}

function def(type: string, taint: PlaybookTaint = "untrusted"): PlaybookNodeType {
	return {
		type,
		label: type,
		category: "enrichment",
		description: "",
		inputs: [],
		required_scopes: ["admin", "analyst"],
		output_kind: "generic",
		risk: "read",
		taint
	}
}

function bn(id: string, d: PlaybookNodeType, bindings: Record<string, PlaybookBinding> = {}, foreach: BuilderNode["data"]["foreach"] = null): BuilderNode {
	return { id, type: "playbook", position: { x: 0, y: 0 }, data: { def: d, bindings, result: null, params: {}, foreach } }
}

const WF = () => bn("wf", def(SHUFFLE_WORKFLOW_TYPE.read), { workflow_id: "wf-1" })
const VT = () => bn("vt", def("virustotal_ioc"))
const reader = (binding: PlaybookBinding, foreach: BuilderNode["data"]["foreach"] = null) => bn("f", fileReadDef(), { file_id: binding }, foreach)
const labels = (id: string) => ({ wf: "export_workflow_1", vt: "virustotal_reputation_1", m: "format_1" })[id] ?? id

describe("the mirror stays equal to the backend (SB-26B drift)", () => {
	it("fILE_ID_SHUFFLE_SOURCES is taint.py's, built from shuffle.py SHUFFLE_TYPES (BLOCK_TYPE over action/workflow × risks)", () => {
		expect(/^from app\.playbooks\.domain\.shuffle import SHUFFLE_TYPES as SHUFFLE_RUN_TYPES$/m.test(TAINT_PY)).toBe(true)
		expect(/^FILE_ID_SHUFFLE_SOURCES: FrozenSet\[str\] = SHUFFLE_RUN_TYPES$/m.test(TAINT_PY)).toBe(true)
		expect(/^SHUFFLE_TYPES: FrozenSet\[str\] = SHUFFLE_ACTION_TYPES \| SHUFFLE_WORKFLOW_TYPES$/m.test(SHUFFLE_PY)).toBe(true)
		expect(SHUFFLE_PY).toContain('BLOCK_TYPE: Dict[Tuple[str, str], str] = {(kind, r): f"shuffle_{kind}_{r}" for kind in ("action", "workflow") for r in RISKS}')
		const expected = ["action", "workflow"].flatMap(kind => SHUFFLE_RISKS.map(r => `shuffle_${kind}_${r}`))
		expect([...FILE_ID_SHUFFLE_SOURCES].sort()).toEqual(expected.sort())
		expect(FILE_ID_SHUFFLE_SOURCES.has(SHUFFLE_WORKFLOW_GENERIC)).toBe(false)
		expect(REFUSES_UNTRUSTED_FILE).toEqual({ shuffle_file_read: ["file_id"] })
	})

	it("fileIdShuffleSource follows taint.py's rules, and file_id_source lives in unsafe_command_inputs", () => {
		const fn = TAINT_PY.substring(TAINT_PY.indexOf("def file_id_source("), TAINT_PY.indexOf("def file_id_source_allowed("))
		for (const part of ["_foreach_ref(node) is not None", "isinstance(binding, NodeRef)", "BLOCK_ERROR_PATH", "FILE_ID_SHUFFLE_SOURCES", "_foreach_ref(src) is not None", "untrusted_input_sources(graph, src.id, taint)"]) {
			expect(fn).toContain(part)
		}
		const unsafe = TAINT_PY.substring(TAINT_PY.indexOf("def unsafe_command_inputs("))
		expect(unsafe).toContain("file_id_source(graph, node, name, taint) is not None")
	})

	it("keeps FILE_UNTRUSTED_ID word for word, and the server's help says what the hint says", () => {
		expect(pyText("FILE_UNTRUSTED_ID")).toBe(FILE_UNTRUSTED_ID)
		expect(FILE_UNTRUSTED_ID).toContain("or come straight from a Shuffle block that runs earlier in this playbook")
		expect(FILE_SOURCE_HINT).toContain("or comes from a Shuffle block that runs earlier in this playbook")
		expect(FILE_SOURCE_HINT).toContain("chosen while building the playbook")
		const start = NODES_PY.indexOf('type="shuffle_file_read"')
		const entry = NODES_PY.substring(start, NODES_PY.indexOf("\n)\n", start))
		expect(entry).toContain("a Shuffle block that runs earlier in this playbook")
		expect(OUTPUTS_PY).toContain('"file_id_from",')
	})
})

describe("fileIdShuffleSource (SB-26B)", () => {
	it("names a Shuffle action or workflow-run block bound directly, of every risk", () => {
		for (const type of [...Object.values(SHUFFLE_ACTION_TYPE), ...Object.values(SHUFFLE_WORKFLOW_TYPE)]) {
			const src = bn("wf", def(type))
			const f = reader({ node: "wf", path: "result.file_id" })
			expect(fileIdShuffleSource(f, "file_id", [f, src]), type).toBe("wf")
			expect(refusedFileId(f, [f, src], labels), type).toEqual([])
		}
	})

	it("refuses every other fetched source", () => {
		const wf = WF()
		const fmt = bn("m", def("format", "propagate"), { template: "{{1}}", value1: { node: "wf", path: "result.file_id" } })
		const fedWf = bn("wf", def(SHUFFLE_ACTION_TYPE.read), { "arg.text": { node: "vt", path: "id" } })
		const loopWf = bn("wf", def(SHUFFLE_WORKFLOW_TYPE.read), {}, { node: "l", path: "items" })
		const cases: [string, BuilderNode, BuilderNode[]][] = [
			["virustotal", reader({ node: "vt", path: "id" }), [VT()]],
			["format in between", reader({ node: "m", path: "text" }), [wf, fmt]],
			["current item", reader({ item: "" }, { node: "wf", path: "steps" }), [wf]],
			["a looping reader", reader({ node: "wf", path: "result.file_id" }, { node: "wf", path: "steps" }), [wf]],
			["a looping source", reader({ node: "wf", path: "items.0.result.file_id" }), [loopWf, bn("l", def("merge", "propagate"))]],
			["block_error", reader({ node: "wf", path: "block_error" }), [wf]],
			["a Shuffle source fed by VirusTotal", reader({ node: "wf", path: "result.file_id" }), [fedWf, VT()]],
			["a sub-playbook block", reader({ node: "sp", path: "result" }), [bn("sp", def("subplaybook", "propagate"))]],
			["a datastore read", reader({ node: "ds", path: "value" }), [bn("ds", def("shuffle_datastore_read"))]],
			["the generic workflow type", reader({ node: "g", path: "result" }), [bn("g", def(SHUFFLE_WORKFLOW_GENERIC))]]
		]
		for (const [name, f, others] of cases) {
			expect(fileIdShuffleSource(f, "file_id", [f, ...others]), name).toBeNull()
		}
		// the VirusTotal row is still listed by refusedFileId, the Shuffle one never
		const f = reader({ node: "vt", path: "id" })
		expect(refusedFileId(f, [f, VT()], labels).map(r => [r.input, r.origin.name])).toEqual([["file_id", "virustotal_reputation_1"]])
		// SB-26B review: a Shuffle block that can't give the id has its own warning, saying why (refusedFileShuffleSources)
		const laundered = reader({ node: "wf", path: "result.file_id" })
		expect(refusedFileId(laundered, [laundered, fedWf, VT()], labels)).toEqual([])
		expect(refusedFileShuffleSources(laundered, [laundered, fedWf, VT()], labels).map(r => [r.input, r.kind, r.origin?.name])).toEqual([
			["file_id", "fed", "virustotal_reputation_1"]
		])
		// a typed id or another input is never a Shuffle source
		const typed = reader(FILE_A)
		expect(fileIdShuffleSource(typed, "file_id", [typed, wf])).toBeNull()
		expect(fileIdShuffleSource(reader({ node: "wf" }), "other", [wf])).toBeNull()
	})

	it("refusedFileId leaves the allowed row out on the server's kinds too", () => {
		const d = fileReadDef()
		d.inputs = d.inputs.map(i => ({ ...i, refuses_untrusted_kind: "file_id" as const }))
		const direct = bn("f", d, { file_id: { node: "wf", path: "result.file_id" } })
		expect(refusedFileId(direct, [direct, WF()], labels)).toEqual([])
		const fetched = bn("f", d, { file_id: { node: "vt", path: "id" } })
		expect(refusedFileId(fetched, [fetched, VT()], labels).map(r => r.input)).toEqual(["file_id"])
	})

	it("shuffleFileSourceOk judges a source for a reader", () => {
		const f = reader("")
		const nodes: GraphNodeLike[] = [f, WF(), VT()]
		expect(shuffleFileSourceOk(f, WF(), nodes)).toBe(true)
		expect(shuffleFileSourceOk(f, VT(), nodes)).toBe(false)
		expect(shuffleFileSourceOk(reader("", { node: "wf", path: "steps" }), WF(), nodes)).toBe(false)
	})
})

describe("the datapath picker on a Shuffle file id (SB-26B)", () => {
	beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
	afterEach(() => vi.unstubAllGlobals())

	function picker(node: BuilderNode, others: BuilderNode[], input = "file_id") {
		const ctx = {
			nodes: ref([node, ...others]),
			edges: ref([]),
			nodeLabels: ref({ wf: "export_workflow_1", vt: "virustotal_reputation_1", f: "read_file_1" }),
			entities: reactive({ ip: "", hostname: "" }),
			ENTITY_TYPES: [{ key: "ip", label: "IP", placeholder: "IP address" }],
			onBindSelect: vi.fn(),
			setNodeRefPath: vi.fn(),
			setItemRefPath: vi.fn(),
			setForeachNode: vi.fn(),
			setForeachPath: vi.fn()
		}
		const inp = node.data.def.inputs.find(i => i.name === input) ?? { name: input, label: input, kind: "entity" as const, required: false }
		return mount(DatapathPicker, { props: { node, input: inp, mode: "input" }, global: { provide: { [BuilderKey]: ctx } } })
	}

	function row(w: ReturnType<typeof picker>, label: string) {
		const r = w.findAll("button.rb-dp-row").find(b => b.text().includes(label))
		if (!r) throw new Error(`no row ${label}`)
		return r
	}

	it("tags the Shuffle block allowed and keeps VirusTotal refused with the server's reason", () => {
		const w = picker(reader(""), [WF(), VT()])
		const ok = row(w, "export_workflow_1").find("[data-test='dp-file-ok']")
		expect(ok.text()).toBe(FILE_FROM_SHUFFLE_TAG)
		expect(ok.attributes("title")).toBe(FILE_FROM_SHUFFLE_TITLE)
		expect(row(w, "export_workflow_1").find("[data-test='dp-untrusted']").exists()).toBe(false)
		const vt = row(w, "virustotal_reputation_1").find("[data-test='dp-untrusted']")
		expect(vt.text()).toBe("Untrusted: refused here")
		expect(vt.attributes("title")).toBe(FILE_UNTRUSTED_ID)
		expect(row(w, "virustotal_reputation_1").find("[data-test='dp-file-ok']").exists()).toBe(false)
	})

	it("a Shuffle block fed by fetched data stays refused", () => {
		const fed = bn("wf", def(SHUFFLE_ACTION_TYPE.read), { "arg.text": { node: "vt", path: "id" } })
		const w = picker(reader(""), [fed, VT()])
		expect(row(w, "export_workflow_1").find("[data-test='dp-file-ok']").exists()).toBe(false)
		expect(row(w, "export_workflow_1").find("[data-test='dp-untrusted']").exists()).toBe(true)
		// SB-26B review: its title says why (fetched data reaches its own inputs), not that Shuffle blocks are allowed
		expect(row(w, "export_workflow_1").find("[data-test='dp-untrusted']").attributes("title")).toBe(FILE_SHUFFLE_SOURCE_FED)
	})

	it("another block's input is never tagged allowed", () => {
		const cmdDef = def("velociraptor_command")
		cmdDef.inputs = [{ name: "command", label: "Command", kind: "literal", required: true }]
		const w = picker(bn("c", cmdDef, { command: "" }), [WF()], "command")
		expect(w.find("[data-test='dp-file-ok']").exists()).toBe(false)
	})
})

describe("the result names the block that gave the id (SB-26B)", () => {
	it("reads file_id_from defensively", () => {
		expect(fileIdFromOf({ file_id_from: "wf" })).toBe("wf")
		expect(fileIdFromOf({ file_id_from: " sp/wf " })).toBe("sp/wf")
		expect(fileIdFromOf({ file_id_from: 3 })).toBeNull()
		expect(fileIdFromOf({ file_id_from: "" })).toBeNull()
		expect(fileIdFromOf({ file_id_from: "a".repeat(FILE_ID_FROM_MAX + 1) })).toBeNull()
		expect(fileIdFromOf({ file_id_from: "w‮f" })).toBeNull()
		expect(fileIdFromOf(null)).toBeNull()
		expect(fileResultView(textResult({ file_id_from: "wf" })).fileIdFrom).toBe("wf")
		expect(fileResultView({ ...notFoundResult(), file_id_from: "wf" }).fileIdFrom).toBe("wf")
		expect(fileResultView(textResult()).fileIdFrom).toBeNull()
	})

	function render(data: unknown, status = "ok", blockLabels: Record<string, string> = { wf: "export_workflow_1" }) {
		return mount(ShuffleFileResult, { props: { data, status, label: "read_file_1", blockLabels } })
	}

	it("shows 'File id from: <block name>' as text, the id when the block has no name", () => {
		const w = render(textResult({ file_id_from: "wf" }))
		const line = w.find("[data-test='sf-file-id-from']")
		expect(line.text()).toBe(`${FILE_ID_FROM_LABEL}: export_workflow_1`)
		expect(line.find("bdi").exists()).toBe(true)
		expect(w.find("[data-test='sf-content']").exists()).toBe(true)
		// an inner block of an expanded sub-playbook reads as the run timeline names it (outer block › inner id)
		const unnamed = render(textResult({ file_id_from: "sp/wf" }))
		expect(unnamed.find("[data-test='sf-file-id-from']").text()).toBe(`${FILE_ID_FROM_LABEL}: sp › wf`)
		const top = render(textResult({ file_id_from: "w2" }))
		expect(top.find("[data-test='sf-file-id-from']").text()).toBe(`${FILE_ID_FROM_LABEL}: w2`)
		const markup = render(textResult({ file_id_from: "wf" }), "ok", { wf: "<b>x</b>" })
		expect(markup.find("[data-test='sf-file-id-from']").text()).toBe(`${FILE_ID_FROM_LABEL}: <b>x</b>`)
		expect(markup.find("[data-test='sf-file-id-from'] b").exists()).toBe(false)
	})

	it("is shown on a failed read too, and not for a typed id", () => {
		const failed = render({ file_id_from: "wf" }, "error")
		expect(failed.find("[data-test='sf-file-id-from']").text()).toBe(`${FILE_ID_FROM_LABEL}: export_workflow_1`)
		expect(failed.find("[data-test='sf-details']").exists()).toBe(false)
		expect(render(textResult()).find("[data-test='sf-file-id-from']").exists()).toBe(false)
		expect(render({ found: true }, "error").find("[data-test='sf-result']").exists()).toBe(false)
	})
})
