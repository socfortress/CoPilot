/**
 * SB-26B review fixes. A Shuffle block the file id is bound straight to but that still can't give it (fetched data
 * reaches its own inputs, or it or the file read loops) is reported with its own reason, mirrored word for word from
 * domain/shuffle.py, in the warning and the picker's title, never the text that says Shuffle blocks are allowed. A
 * Sub-playbook block's output is left to the server ("Checked when validated"), which judges the expanded graph. The
 * engine's supplier text says what happened. "File id from" names an expanded block by its Sub-playbook block.
 */
import type { BuilderNode } from "../useBlockPlacement"
import type { PlaybookBinding, PlaybookNodeType, PlaybookTaint } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, reactive, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import DatapathPicker from "../DatapathPicker.vue"
import { fileIdFromSubplaybook, fileIdShuffleSource, refusedFileId, refusedFileShuffleSources, shuffleFileSourceRefusal } from "../datapaths"
import { SHUFFLE_ACTION_TYPE, SHUFFLE_WORKFLOW_TYPE } from "../shuffle"
import ShuffleFileResult from "../ShuffleFileResult.vue"
import {
	FILE_FROM_SUBPLAYBOOK_TAG,
	FILE_FROM_SUBPLAYBOOK_TITLE,
	FILE_ID_FROM_LABEL,
	FILE_ID_SOURCE_REFUSED,
	FILE_SHUFFLE_SOURCE_FED,
	FILE_SHUFFLE_SOURCE_LOOPED,
	FILE_UNTRUSTED_ID,
	fileShuffleRefusalText
} from "../shuffleFiles"
import { fileReadDef, textResult } from "./fixtures/shuffleFiles"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../clipboard", () => ({ writeClipboard: vi.fn(async () => true) }))

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")
const SHUFFLE_PY = readFileSync(join(BACKEND, "domain/shuffle.py"), "utf8").replace(/\r\n/g, "\n")
const TAINT_PY = readFileSync(join(BACKEND, "domain/taint.py"), "utf8").replace(/\r\n/g, "\n")
const VALIDATE_PY = readFileSync(join(BACKEND, "domain/validate.py"), "utf8").replace(/\r\n/g, "\n")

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
const SP = () => bn("sp", def("subplaybook"), { playbook: "p1" })
const FED = () => bn("wf", def(SHUFFLE_ACTION_TYPE.read), { "arg.text": { node: "vt", path: "id" } })
const LOOPED = () => bn("wf", def(SHUFFLE_WORKFLOW_TYPE.read), { workflow_id: "wf-1" }, { node: "l", path: "items" })
const reader = (binding: PlaybookBinding, foreach: BuilderNode["data"]["foreach"] = null) => bn("f", fileReadDef(), { file_id: binding }, foreach)
const labels = (id: string) => ({ wf: "export_workflow_1", vt: "virustotal_reputation_1", sp: "export_sub" })[id] ?? id

describe("the texts stay equal to the backend (drift)", () => {
	it("mirrors FILE_SHUFFLE_SOURCE_FED, FILE_SHUFFLE_SOURCE_LOOPED and FILE_ID_SOURCE_REFUSED word for word", () => {
		expect(pyText("FILE_SHUFFLE_SOURCE_FED")).toBe(FILE_SHUFFLE_SOURCE_FED)
		expect(pyText("FILE_SHUFFLE_SOURCE_LOOPED")).toBe(FILE_SHUFFLE_SOURCE_LOOPED)
		expect(pyText("FILE_ID_SOURCE_REFUSED")).toBe(FILE_ID_SOURCE_REFUSED)
		expect(FILE_ID_SOURCE_REFUSED).toContain("failed or found nothing")
		expect(fileShuffleRefusalText("fed")).toBe(FILE_SHUFFLE_SOURCE_FED)
		expect(fileShuffleRefusalText("looped")).toBe(FILE_SHUFFLE_SOURCE_LOOPED)
	})

	it("the mirror follows taint.py file_id_shuffle_refusal (fed first, by input name; else looped)", () => {
		const fn = TAINT_PY.substring(TAINT_PY.indexOf("def file_id_shuffle_refusal("), TAINT_PY.indexOf("def file_id_source_allowed("))
		for (const part of ['return ("fed", src.id, fed[sorted(fed)[0]])', 'return ("looped", src.id, None)', "FILE_ID_SHUFFLE_SOURCES"]) {
			expect(fn).toContain(part)
		}
		expect(VALIDATE_PY).toContain("file_id_shuffle_refusal(graph, node, input_name, taint)")
	})
})

describe("shuffleFileSourceRefusal and refusedFileShuffleSources", () => {
	it("names why, and nothing for an allowed or another kind of source", () => {
		expect(shuffleFileSourceRefusal(reader(""), WF(), [WF()])).toBeNull()
		expect(shuffleFileSourceRefusal(reader(""), VT(), [VT()])).toBeNull()
		expect(shuffleFileSourceRefusal(reader(""), SP(), [SP()])).toBeNull()
		const fed = shuffleFileSourceRefusal(reader(""), FED(), [FED(), VT()], labels)
		expect(fed?.kind).toBe("fed")
		expect(fed?.origin?.name).toBe("virustotal_reputation_1")
		expect(shuffleFileSourceRefusal(reader(""), LOOPED(), [LOOPED()])).toEqual({ kind: "looped" })
		// the file read looping, its Shuffle block clean: looped too
		expect(shuffleFileSourceRefusal(reader("", { node: "wf", path: "steps" }), WF(), [WF()])).toEqual({ kind: "looped" })
	})

	it("lists a refused Shuffle source apart from refusedFileId, the generic rows unchanged", () => {
		const f = reader({ node: "wf", path: "result.file_id" })
		expect(refusedFileId(f, [f, FED(), VT()], labels)).toEqual([])
		const rows = refusedFileShuffleSources(f, [f, FED(), VT()], labels)
		expect(rows.map(r => [r.input, r.kind, r.shuffle.name, r.origin?.name])).toEqual([["file_id", "fed", "export_workflow_1", "virustotal_reputation_1"]])
		const g = reader({ node: "wf", path: "items.0.result.file_id" })
		expect(refusedFileShuffleSources(g, [g, LOOPED()], labels).map(r => [r.kind, r.origin])).toEqual([["looped", undefined]])
		// allowed, VirusTotal, a trusted path of a looping block: no Shuffle row
		const ok = reader({ node: "wf", path: "result.file_id" })
		expect(refusedFileShuffleSources(ok, [ok, WF()], labels)).toEqual([])
		const vt = reader({ node: "vt", path: "id" })
		expect(refusedFileShuffleSources(vt, [vt, VT()], labels)).toEqual([])
		expect(refusedFileId(vt, [vt, VT()], labels).map(r => r.input)).toEqual(["file_id"])
		const status = reader({ node: "wf", path: "block_status" })
		expect(refusedFileShuffleSources(status, [status, LOOPED()], labels, ["block_status"])).toEqual([])
	})

	it("leaves a Sub-playbook block's output to the server", () => {
		const f = reader({ node: "sp", path: "result.file_id" })
		expect(fileIdFromSubplaybook(f, "file_id", [f, SP()])).toBe(true)
		expect(fileIdShuffleSource(f, "file_id", [f, SP()])).toBeNull()
		expect(refusedFileId(f, [f, SP()], labels)).toEqual([])
		expect(refusedFileShuffleSources(f, [f, SP()], labels)).toEqual([])
		expect(fileIdFromSubplaybook(reader({ node: "vt", path: "id" }), "file_id", [VT()])).toBe(false)
		expect(fileIdFromSubplaybook(reader({ item: "" }, { node: "sp", path: "items" }), "file_id", [SP()])).toBe(false)
	})
})

describe("the picker (SB-26B review)", () => {
	beforeEach(() => vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} })))
	afterEach(() => vi.unstubAllGlobals())

	function picker(node: BuilderNode, others: BuilderNode[]) {
		const ctx = {
			nodes: ref([node, ...others]),
			edges: ref([]),
			nodeLabels: ref({ wf: "export_workflow_1", vt: "virustotal_reputation_1", sp: "export_sub", f: "read_file_1" }),
			entities: reactive({ ip: "", hostname: "" }),
			ENTITY_TYPES: [{ key: "ip", label: "IP", placeholder: "IP address" }],
			onBindSelect: vi.fn(),
			setNodeRefPath: vi.fn(),
			setItemRefPath: vi.fn(),
			setForeachNode: vi.fn(),
			setForeachPath: vi.fn()
		}
		const inp = node.data.def.inputs.find(i => i.name === "file_id") ?? { name: "file_id", label: "file_id", kind: "entity" as const, required: false }
		return mount(DatapathPicker, { props: { node, input: inp, mode: "input" }, global: { provide: { [BuilderKey]: ctx } } })
	}

	function row(w: ReturnType<typeof picker>, label: string) {
		const r = w.findAll("button.rb-dp-row").find(b => b.text().includes(label))
		if (!r) throw new Error(`no row ${label}`)
		return r
	}

	it("a looping Shuffle block's refused tag says why", () => {
		const w = picker(reader(""), [LOOPED()])
		const tag = row(w, "export_workflow_1").find("[data-test='dp-untrusted']")
		expect(tag.attributes("title")).toBe(FILE_SHUFFLE_SOURCE_LOOPED)
	})

	it("a Sub-playbook block reads 'Checked when validated', never refused; VirusTotal keeps the server's text", () => {
		const w = picker(reader(""), [SP(), VT()])
		const sp = row(w, "export_sub")
		expect(sp.find("[data-test='dp-untrusted']").exists()).toBe(false)
		const tag = sp.find("[data-test='dp-file-deferred']")
		expect(tag.text()).toBe(FILE_FROM_SUBPLAYBOOK_TAG)
		expect(tag.attributes("title")).toBe(FILE_FROM_SUBPLAYBOOK_TITLE)
		expect(row(w, "virustotal_reputation_1").find("[data-test='dp-untrusted']").attributes("title")).toBe(FILE_UNTRUSTED_ID)
	})
})

describe("'File id from' for a block inside a sub-playbook", () => {
	function render(id: string, blockLabels: Record<string, string>) {
		return mount(ShuffleFileResult, { props: { data: textResult({ file_id_from: id }), status: "ok", label: "read_file_1", blockLabels } })
	}

	it("names the Sub-playbook block, the nested path, then the inner id", () => {
		expect(render("sp/w", { sp: "export_sub" }).find("[data-test='sf-file-id-from']").text()).toBe(`${FILE_ID_FROM_LABEL}: export_sub › w`)
		expect(render("sp/inner/w", { sp: "export_sub" }).find("[data-test='sf-file-id-from']").text()).toBe(`${FILE_ID_FROM_LABEL}: export_sub › inner › w`)
		// a name the result names itself (the canvas has a block by that id) wins
		expect(render("sp/w", { "sp/w": "named" }).find("[data-test='sf-file-id-from']").text()).toBe(`${FILE_ID_FROM_LABEL}: named`)
		// a name is text: markup stays text
		const w = render("sp/w", { sp: "<b>x</b>" })
		expect(w.find("[data-test='sf-file-id-from']").text()).toBe(`${FILE_ID_FROM_LABEL}: <b>x</b> › w`)
		expect(w.find("[data-test='sf-file-id-from'] b").exists()).toBe(false)
	})
})
