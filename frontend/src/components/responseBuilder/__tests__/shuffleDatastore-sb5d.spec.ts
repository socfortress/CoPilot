/**
 * SB-5D: the Shuffle datastore blocks' frontend mirrors stay equal to the backend (parsed from its sources: the taint
 * inputs, the limits, the patterns, the restricted categories, every fixed text, the issue codes, the drift label and
 * the baseline label, the read's mode labels), the predicates keep them out of the Shuffle action / workflow builder,
 * the pure rules say what the server would refuse in a typed key, category or value, and a queued delete's record
 * reads as a view with nothing cut.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { REFUSES_UNTRUSTED_INPUTS } from "../actionDoc"
import { DRIFT_FIELD_LABELS, SHUFFLE_BASELINE_LABEL, SHUFFLE_DATASTORE_BASELINE_LABEL } from "../approvalCard"
import { FALLBACK_OPTION_LABELS } from "../labels"
import {
	DATASTORE_PREVIEW_MAX,
	isShuffleAction,
	isShuffleDatastoreType,
	isShuffleType,
	isShuffleWorkflow,
	NOT_RECORDED,
	SHUFFLE_DATASTORE_TYPE,
	shuffleDatastoreView,
	shuffleSnapshotView
} from "../shuffle"
import * as DS from "../shuffleDatastore"
import { datastoreSnapshot } from "./fixtures/shuffleDatastore"

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")
const SHUFFLE_PY = readFileSync(join(BACKEND, "domain/shuffle.py"), "utf8").replace(/\r\n/g, "\n")
const TAINT_PY = readFileSync(join(BACKEND, "domain/taint.py"), "utf8").replace(/\r\n/g, "\n")
const VALIDATE_PY = readFileSync(join(BACKEND, "domain/validate.py"), "utf8").replace(/\r\n/g, "\n")
const NODES_PY = readFileSync(join(BACKEND, "domain/nodes.py"), "utf8").replace(/\r\n/g, "\n")

/** The right-hand side of `NAME = ...` (a parenthesised block up to its closing line, else the rest of the line). */
function rhs(src: string, name: string): string {
	const m = new RegExp(`^${name}(?:\\s*:[^=\\n]*)?\\s*=\\s*(.*)$`, "m").exec(src)
	if (!m) throw new Error(`${name} not found`)
	if (m[1].trim() !== "(") return m[1]
	const start = (m.index ?? 0) + m[0].length
	const end = src.indexOf("\n)", start)
	if (end < 0) throw new Error(`${name}: no closing parenthesis`)
	return src.substring(start, end)
}

/** Every Python double-quoted string literal in `text`, unescaped and joined (implicit concatenation). */
function pyString(text: string): string {
	const parts = [...text.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map(m => m[1].replace(/\\(.)/g, "$1"))
	if (!parts.length) throw new Error(`no string in ${text}`)
	return parts.join("")
}

function pyRegexSource(name: string): string {
	const m = new RegExp(`^${name}\\s*=\\s*re\\.compile\\(r"((?:[^"\\\\]|\\\\.)*)"\\)`, "m").exec(SHUFFLE_PY)
	if (!m) throw new Error(`${name} not found`)
	return m[1]
}

/** Characters and strings both regexes are tried on. */
const CORPUS: string[] = (() => {
	const out: string[] = [""]
	for (let c = 0; c < 0x80; c++) out.push(String.fromCharCode(c))
	out.push("é", "ß", "ſ", "K", "İ", "ı", " ", "​", "‮", "ü", "Ａ", "٣")
	out.push("a".repeat(128), "a".repeat(129), "a".repeat(127), "copilot", "copilot_", "copilot_x", `copilot_${"a".repeat(64)}`)
	out.push(`copilot_${"a".repeat(65)}`, "copilot_A", "Copilot", "copilot-x", "copilot_a.b-c_d", "isolated:WIN-01", "a@b.c", "x y")
	out.push("{{x}}", "a}}b", "{% if %}", "x %} y", "$exec", ["$", "{x}"].join(""), "$1", "$_", "{x}", "plain {\"a\":1}")
	return out
})()

describe("the backend mirrors (SB-5D drift)", () => {
	it("keeps REFUSES_UNTRUSTED_DATASTORE equal to domain/taint.py DATASTORE_ID_INPUTS", () => {
		const block = /DATASTORE_ID_INPUTS[^=]*=\s*\{([\s\S]*?)\n\}/.exec(TAINT_PY)?.[1] ?? ""
		const parsed: Record<string, string[]> = {}
		for (const m of block.matchAll(/"(\w+)":\s*\[([^\]]*)\]/g)) parsed[m[1]] = [...m[2].matchAll(/"(\w+)"/g)].map(x => x[1])
		expect(Object.keys(parsed)).toHaveLength(3)
		expect(parsed).toEqual(DS.REFUSES_UNTRUSTED_DATASTORE)
	})

	it("leaves REFUSES_UNTRUSTED_INPUTS the command-input mirror alone (no datastore block in it)", () => {
		expect(Object.keys(REFUSES_UNTRUSTED_INPUTS).some(t => t.startsWith("shuffle_datastore"))).toBe(false)
	})

	it("keeps the limits and the default category equal to domain/shuffle.py", () => {
		expect(rhs(SHUFFLE_PY, "MAX_DATASTORE_VALUE_BYTES").trim()).toBe("64 * 1024")
		expect(DS.MAX_DATASTORE_VALUE_BYTES).toBe(64 * 1024)
		expect(DATASTORE_PREVIEW_MAX).toBe(Number(rhs(SHUFFLE_PY, "DATASTORE_PREVIEW_MAX")))
		expect(DS.DATASTORE_LIST_TOP).toBe(Number(rhs(SHUFFLE_PY, "DATASTORE_LIST_TOP")))
		expect(DS.DATASTORE_ITEM_VALUE_MAX).toBe(Number(rhs(SHUFFLE_PY, "DATASTORE_ITEM_VALUE_MAX")))
		expect(DS.MAX_DATASTORE_BLOCKS_PER_RUN).toBe(Number(rhs(SHUFFLE_PY, "MAX_DATASTORE_BLOCKS_PER_RUN")))
		expect(DS.DATASTORE_DEFAULT_CATEGORY).toBe(pyString(rhs(SHUFFLE_PY, "DATASTORE_DEFAULT_CATEGORY")))
		expect(DS.DATASTORE_MODE_LIST).toBe(pyString(rhs(SHUFFLE_PY, "DATASTORE_MODE_LIST")))
	})

	it("matches exactly what the backend's key, category and template patterns match", () => {
		const pairs: [string, RegExp, boolean][] = [
			["DATASTORE_KEY", DS.DATASTORE_KEY_RE, true],
			["DATASTORE_WRITE_KEY", DS.DATASTORE_WRITE_KEY_RE, true],
			["DATASTORE_READ_CATEGORY", DS.DATASTORE_READ_CATEGORY_RE, true],
			["DATASTORE_WRITE_CATEGORY", DS.DATASTORE_WRITE_CATEGORY_RE, true],
			["_TEMPLATE_SYNTAX", DS.DATASTORE_TEMPLATE_RE, false]
		]
		for (const [name, mine, whole] of pairs) {
			const src = pyRegexSource(name)
			const theirs = new RegExp(whole ? `^(?:${src})$` : src)
			for (const s of CORPUS) expect(mine.test(s), `${name} on ${JSON.stringify(s)}`).toBe(theirs.test(s))
		}
	})

	it("keeps the restricted categories and prefixes equal to the backend's", () => {
		const cats = [...rhs(SHUFFLE_PY, "DATASTORE_RESTRICTED_CATEGORIES").matchAll(/"([^"]+)"/g)].map(m => m[1]).sort()
		expect(cats).toEqual([...DS.DATASTORE_RESTRICTED_CATEGORIES].sort())
		const prefixes = [...rhs(SHUFFLE_PY, "DATASTORE_RESTRICTED_PREFIXES").matchAll(/"([^"]+)"/g)].map(m => m[1]).sort()
		expect(prefixes).toEqual([...DS.DATASTORE_RESTRICTED_PREFIXES].sort())
	})

	it("keeps every fixed text word for word", () => {
		const names = [
			"DATASTORE_UNTRUSTED_ID",
			"DATASTORE_NEEDS_KEY",
			"DATASTORE_KEY_INVALID",
			"DATASTORE_WRITE_KEY_INVALID",
			"DATASTORE_CATEGORY_INVALID",
			"DATASTORE_CATEGORY_REFUSED",
			"DATASTORE_CATEGORY_SHAPE",
			"DATASTORE_CATEGORY_RESTRICTED",
			"DATASTORE_VALUE_EMPTY",
			"DATASTORE_VALUE_TOO_LARGE",
			"DATASTORE_VALUE_CONTROL",
			"DATASTORE_VALUE_TEMPLATE",
			"DATASTORE_VALUE_SECRET"
		] as const
		for (const n of names) expect(DS[n], n).toBe(pyString(rhs(SHUFFLE_PY, n)))
	})

	it("names the drift field and the missing baseline as the backend does", () => {
		const labels = rhs(SHUFFLE_PY, "SNAPSHOT_FIELD_LABELS")
		const fieldsBlock = SHUFFLE_PY.substring(SHUFFLE_PY.indexOf("SNAPSHOT_FIELD_LABELS"))
		const digest = /"value_digest":\s*"([^"]+)"/.exec(fieldsBlock)?.[1]
		expect(labels.length).toBeGreaterThan(0)
		expect(digest).toBe("stored value")
		expect(DRIFT_FIELD_LABELS.value_digest).toBe("Stored value")
		const baseline = pyString(rhs(SHUFFLE_PY, "SNAPSHOT_BASELINE_LABEL_DATASTORE"))
		// the backend's label names the entry; the card words it like SH4's "Record of … when it was queued" (the row's
		// queued cell already says "not recorded", so no double negative)
		expect(baseline).toContain("the Shuffle datastore entry")
		expect(SHUFFLE_DATASTORE_BASELINE_LABEL).toBe(SHUFFLE_BASELINE_LABEL.replace("the Shuffle action or workflow", "the Shuffle datastore entry"))
		expect(SHUFFLE_DATASTORE_BASELINE_LABEL).toBe("Record of the Shuffle datastore entry when it was queued")
	})

	it("lists every datastore issue code, and validate.py gives each one a fixed message", () => {
		const codes = [...SHUFFLE_PY.matchAll(/^DATASTORE_ISSUE_(\w+)\s*=\s*"([^"]+)"/gm)].map(m => ({ name: m[1], code: m[2] }))
		expect(codes.map(c => c.code).sort()).toEqual([...DS.DATASTORE_ISSUE_CODES].sort())
		for (const c of codes) expect(VALIDATE_PY).toContain(`_shuffle.DATASTORE_ISSUE_${c.name}:`)
	})

	it("labels the read's modes as nodes.py OPTION_LABELS does", () => {
		const line = /"shuffle_datastore_read":\s*\{"mode":\s*\{([^}]*)\}\}/.exec(NODES_PY)?.[1] ?? ""
		const parsed = Object.fromEntries([...line.matchAll(/"(\w+)":\s*"([^"]+)"/g)].map(m => [m[1], m[2]]))
		expect(parsed).toEqual({ key: "One key", list: "Every key of the category" })
		expect(FALLBACK_OPTION_LABELS.key).toBe(parsed.key)
		expect(FALLBACK_OPTION_LABELS.list).toBe(parsed.list)
	})

	it("names the three block types as domain/shuffle.py DATASTORE_TYPE does", () => {
		const block = rhs(SHUFFLE_PY, "DATASTORE_TYPE") + SHUFFLE_PY.substring(SHUFFLE_PY.indexOf("DATASTORE_TYPE: Dict"), SHUFFLE_PY.indexOf("DATASTORE_RISK"))
		for (const t of Object.values(SHUFFLE_DATASTORE_TYPE)) expect(block).toContain(`"${t}"`)
	})
})

describe("the datastore predicates", () => {
	it("isShuffleDatastoreType is true for exactly the three, and isShuffleType for none of them", () => {
		for (const t of Object.values(SHUFFLE_DATASTORE_TYPE)) {
			expect(isShuffleDatastoreType(t)).toBe(true)
			expect(isShuffleType(t)).toBe(false)
			expect(isShuffleAction(t)).toBe(false)
			expect(isShuffleWorkflow(t)).toBe(false)
		}
		for (const t of ["shuffle_action_read", "shuffle_action_change", "shuffle_workflow", "shuffle_workflow_write", "format", "", null, 3]) {
			expect(isShuffleDatastoreType(t)).toBe(false)
		}
	})

	it("a category is typed or an alert entity; the key is not restricted that way", () => {
		expect(DS.literalOrEntityOnly("shuffle_datastore_write", "category")).toBe(true)
		expect(DS.literalOrEntityOnly("shuffle_datastore_read", "category")).toBe(true)
		expect(DS.literalOrEntityOnly("shuffle_datastore_read", "key")).toBe(false)
		expect(DS.literalOrEntityOnly("format", "category")).toBe(false)
		expect(DS.isDatastoreIdInput("shuffle_datastore_delete", "key")).toBe(true)
		expect(DS.isDatastoreIdInput("shuffle_datastore_write", "value")).toBe(false)
		expect(DS.isDatastoreIdInput("velociraptor_command", "command")).toBe(false)
	})
})

describe("keyProblem", () => {
	it("a read takes _, a write or a delete refuses it", () => {
		expect(DS.keyProblem("a_b", undefined, false)).toBeNull()
		expect(DS.keyProblem("a_b", undefined, true)).toBe(DS.DATASTORE_WRITE_KEY_INVALID)
		expect(DS.keyProblem("isolated:WIN-01", undefined, true)).toBeNull()
	})

	it("refuses a key ending with _<category> or equal to it (the category blank: copilot)", () => {
		expect(DS.keyProblem("x_copilot", undefined, false)).toBe(DS.DATASTORE_KEY_INVALID)
		expect(DS.keyProblem("x_copilot", "", false)).toBe(DS.DATASTORE_KEY_INVALID)
		expect(DS.keyProblem("copilot", "copilot", true)).toBe(DS.DATASTORE_KEY_INVALID)
		expect(DS.keyProblem("X_ALERTS", "alerts", false)).toBe(DS.DATASTORE_KEY_INVALID)
		// a category bound to an entity isn't known yet: the suffix check waits for the run
		expect(DS.keyProblem("x_copilot", null, false)).toBeNull()
	})

	it("refuses a key of the wrong shape or length, or a secret-looking one", () => {
		expect(DS.keyProblem("a".repeat(128), undefined, true)).toBeNull()
		expect(DS.keyProblem("a".repeat(129), undefined, true)).toBe(DS.DATASTORE_KEY_INVALID)
		expect(DS.keyProblem("a b", undefined, false)).toBe(DS.DATASTORE_KEY_INVALID)
		expect(DS.keyProblem("a/b", undefined, false)).toBe(DS.DATASTORE_KEY_INVALID)
		expect(DS.keyProblem("AKIAABCDEFGHIJKLMNOP", undefined, false)).toBe(DS.DATASTORE_KEY_INVALID)
	})
})

describe("categoryProblem", () => {
	it("follows the backend's order: shape, restricted (read and write), then the write rule", () => {
		expect(DS.categoryProblem("", true)).toBeNull()
		expect(DS.categoryCheck("", true).category).toBe("copilot")
		expect(DS.categoryProblem("Copilot_X", true)).toBeNull()
		expect(DS.categoryCheck("Copilot_X", true).category).toBe("copilot_x")
		expect(DS.categoryProblem("copilot_", true)).toBe(DS.DATASTORE_CATEGORY_SHAPE)
		expect(DS.categoryProblem("shuffle_cache", false)).toBe(DS.DATASTORE_CATEGORY_RESTRICTED)
		expect(DS.categoryProblem("shuffle_cache", true)).toBe(DS.DATASTORE_CATEGORY_RESTRICTED)
		expect(DS.categoryProblem("vulns", false)).toBe(DS.DATASTORE_CATEGORY_RESTRICTED)
		expect(DS.categoryProblem("protected", true)).toBe(DS.DATASTORE_CATEGORY_RESTRICTED)
		expect(DS.categoryProblem("alerts", true)).toBe(DS.DATASTORE_CATEGORY_REFUSED)
		expect(DS.categoryProblem("alerts", false)).toBeNull()
		expect(DS.categoryProblem("bad/cat", false)).toBe(DS.DATASTORE_CATEGORY_INVALID)
		expect(DS.normCategory(" Default ")).toBe("")
		expect(DS.normCategory("My Cat")).toBe("my_cat")
	})
})

describe("valueStats", () => {
	it("counts UTF-8 bytes against 64 KB", () => {
		expect(DS.valueStats("é").bytes).toBe(2)
		expect(DS.valueStats("😀").bytes).toBe(4)
		expect(DS.valueStats("a".repeat(65536)).over).toBe(false)
		expect(DS.valueStats("a".repeat(65537)).over).toBe(true)
		expect(DS.valueCounterText(DS.valueStats("a".repeat(1234)))).toBe("1,234 of 65,536 bytes (64 KB, UTF-8)")
	})

	it("flags a control, format or surrogate character but not a tab or a line break", () => {
		expect(DS.valueStats("a\tb\nc").control).toBe(false)
		expect(DS.valueStats("a\rb").control).toBe(true)
		expect(DS.valueStats("a\u0007").control).toBe(true)
		expect(DS.valueStats("exe‮txt").control).toBe(true)
		expect(DS.valueStats("x\uD800y").control).toBe(true)
	})

	it("flags template syntax and secret-looking text, never plain JSON", () => {
		expect(DS.valueStats("{{x}}").template).toBe(true)
		expect(DS.valueStats("{% if %}").template).toBe(true)
		expect(DS.valueStats("run $exec").template).toBe(true)
		expect(DS.valueStats("{\"by\":\"playbook\",\"n\":1}").template).toBe(false)
		expect(DS.valueStats("AKIAABCDEFGHIJKLMNOP").secretLike).toBe(true)
		expect(DS.valueStats("password=hunter2").secretLike).toBe(true)
		expect(DS.valueStats("{\"by\":\"playbook\"}").secretLike).toBe(false)
	})
})

describe("valueStats on large values", () => {
	it("flags credentials in a URL", () => {
		expect(DS.secretLike("see https://user:hunter2@example.com/x")).toBe(true)
		expect(DS.secretLike("see https://example.com/x@y")).toBe(false)
	})

	it("stays fast on a 64 KB value built to make a regex backtrack (the counter runs on every keystroke)", () => {
		const start = Date.now()
		for (const s of ["a".repeat(65536), "a:".repeat(32768), "://".repeat(21845), "://a:".repeat(13107), "eyJ".repeat(21845), `${"x".repeat(65000)} bearer`]) {
			DS.valueStats(s)
		}
		expect(Date.now() - start).toBeLessThan(750)
	})
})

describe("datastoreFieldNotes", () => {
	it("a key or value bound to an entity or a block output says it is checked when the block runs, with no counter", () => {
		const entity = DS.datastoreFieldNotes("shuffle_datastore_write", "value", { value: { entity: "hostname" } })
		expect(entity.boundNote).toBe(DS.BOUND_NOTE)
		expect(entity.counter).toBeNull()
		const node = DS.datastoreFieldNotes("shuffle_datastore_write", "key", { key: { node: "a", path: "x" } })
		expect(node.boundNote).toBe(DS.BOUND_NOTE)
		expect(node.counter).toBeNull()
	})

	it("a typed value gets the counter and every warning that applies, and no hint of its own (the server's help says it)", () => {
		const n = DS.datastoreFieldNotes("shuffle_datastore_write", "value", { value: "{{x}} password=abc" })
		expect(n.counter?.text).toBe(DS.valueCounterText(DS.valueStats("{{x}} password=abc")))
		expect(n.help).toEqual([])
		expect(n.warnings).toEqual([DS.DATASTORE_VALUE_TEMPLATE, DS.DATASTORE_VALUE_SECRET])
	})

	it("the key's problem by type, nothing for a typed key of a read listing its category, and a bound one still checked", () => {
		expect(DS.datastoreFieldNotes("shuffle_datastore_read", "key", { key: "a_b" }).help).toEqual([])
		expect(DS.datastoreFieldNotes("shuffle_datastore_read", "key", { key: "a_b" }).warnings).toEqual([])
		const w = DS.datastoreFieldNotes("shuffle_datastore_write", "key", { key: "a_b" })
		expect(w.help).toEqual([])
		expect(w.warnings).toEqual([DS.DATASTORE_WRITE_KEY_INVALID])
		const list = DS.datastoreFieldNotes("shuffle_datastore_read", "key", { key: "a b", mode: "list" })
		expect(list).toEqual({ help: [], warnings: [], counter: null, boundNote: null })
		const bound = DS.datastoreFieldNotes("shuffle_datastore_read", "key", { key: { node: "vt", path: "x" }, mode: "list" })
		expect(bound).toEqual({ help: [DS.LIST_MODE_KEY_NOTE], warnings: [], counter: null, boundNote: null })
	})

	it("listModeKeyBound: only a read listing its category whose key is bound to a value", () => {
		expect(DS.listModeKeyBound({ mode: "list", key: { node: "vt", path: "x" } })).toBe(true)
		expect(DS.listModeKeyBound({ mode: "list", key: { item: "" } })).toBe(true)
		expect(DS.listModeKeyBound({ mode: "list", key: { entity: "host" } })).toBe(true)
		expect(DS.listModeKeyBound({ mode: "list", key: "seen:1" })).toBe(false)
		expect(DS.listModeKeyBound({ mode: "list", key: "" })).toBe(false)
		expect(DS.listModeKeyBound({ mode: "list" })).toBe(false)
		expect(DS.listModeKeyBound({ mode: "key", key: { node: "vt", path: "x" } })).toBe(false)
		expect(DS.listModeKeyBound(null)).toBe(false)
	})

	it("the category's rule on a write, and what it is stored as", () => {
		const n = DS.datastoreFieldNotes("shuffle_datastore_write", "category", { category: "Copilot_X" })
		expect(n.help).toEqual(["Stored as copilot_x"])
		expect(n.warnings).toEqual([])
		expect(DS.datastoreFieldNotes("shuffle_datastore_delete", "category", { category: "alerts" }).warnings).toEqual([DS.DATASTORE_CATEGORY_REFUSED])
		expect(DS.datastoreFieldNotes("shuffle_datastore_read", "category", { category: "" }).help).toEqual([])
	})

	it("says nothing for another block or input", () => {
		expect(DS.datastoreFieldNotes("format", "key", { key: "a_b" })).toEqual({ help: [], warnings: [], counter: null, boundNote: null })
		expect(DS.datastoreFieldNotes("shuffle_datastore_read", "mode", { mode: "key" }).help).toEqual([])
	})
})

describe("shuffleDatastoreView", () => {
	it("is null for an action, a workflow or a host snapshot, and for none", () => {
		expect(shuffleDatastoreView({ target_snapshot: { kind: "shuffle_action", app_name: "x", action: "y" } })).toBeNull()
		expect(shuffleDatastoreView({ target_snapshot: { kind: "shuffle_workflow", workflow_name: "w" } })).toBeNull()
		expect(shuffleDatastoreView({ target_snapshot: { hostname: "dc01" } })).toBeNull()
		expect(shuffleDatastoreView({ target_snapshot: null })).toBeNull()
		expect(shuffleDatastoreView(null)).toBeNull()
		// and the action / workflow view never reads a datastore record
		expect(shuffleSnapshotView({ target_snapshot: datastoreSnapshot() })).toBeNull()
	})

	it("reads the record: key, category, preview, size, edited, org ref", () => {
		const v = shuffleDatastoreView({ target_snapshot: datastoreSnapshot() })
		expect(v?.key).toBe("isolated:WIN-01")
		expect(v?.category).toBe("copilot")
		expect(v?.preview).toBe("{\"by\":\"playbook\",\n\"host\":\"WIN-01\"}")
		expect(v?.sizeText).toBe("1,234 bytes")
		expect(v?.previewCaption).toBeNull()
		expect(v?.orgRef).toBe("0123456789ab")
		expect(v?.edited?.utc).toBe(new Date(1764150000 * 1000).toISOString())
		expect(v?.capturedAt?.utc).toBe("2026-11-26T10:00:00.000Z")
		expect(v?.hiddenChars).toBe(false)
	})

	it("reads edited as seconds or milliseconds, and shows an odd value as recorded", () => {
		expect(shuffleDatastoreView({ target_snapshot: datastoreSnapshot({ edited: 1764150000000 }) })?.edited?.utc).toBe(new Date(1764150000000).toISOString())
		const odd = shuffleDatastoreView({ target_snapshot: datastoreSnapshot({ edited: 9e300 }) })
		expect(odd?.edited).toBeNull()
		expect(odd?.editedRaw).toBe(String(9e300))
		const none = shuffleDatastoreView({ target_snapshot: datastoreSnapshot({ edited: null }) })
		expect(none?.edited).toBeNull()
		expect(none?.editedRaw).toBe("")
	})

	it("says a cut preview's size, keeps line breaks and never shortens the preview itself", () => {
		const long = `${"x".repeat(300)}\n${"y".repeat(300)}`
		const v = shuffleDatastoreView({ target_snapshot: datastoreSnapshot({ value_preview: long, value_preview_truncated: true, value_bytes: 70000 }) })
		expect(v?.previewCaption).toBe("Preview: first 500 characters of 70,000 bytes")
		expect(v?.preview).toBe(long)
		expect(v?.preview).toHaveLength(601)
		const noSize = shuffleDatastoreView({ target_snapshot: datastoreSnapshot({ value_preview_truncated: true, value_bytes: "big" }) })
		expect(noSize?.previewCaption).toBe("Preview: first 500 characters")
		expect(noSize?.sizeText).toBe(NOT_RECORDED)
	})

	it("reads a missing field as not recorded and marks hidden characters", () => {
		const v = shuffleDatastoreView({ target_snapshot: { kind: "shuffle_datastore" } })
		expect(v?.key).toBe(NOT_RECORDED)
		expect(v?.category).toBe(NOT_RECORDED)
		expect(v?.orgRef).toBe(NOT_RECORDED)
		expect(v?.preview).toBeNull()
		expect(shuffleDatastoreView({ target_snapshot: datastoreSnapshot({ key: "exe‮txt" }) })?.hiddenChars).toBe(true)
	})
})

const EXECUTOR_PY = readFileSync(join(BACKEND, "services/executor.py"), "utf8").replace(/\r\n/g, "\n")

describe("the SB-9 datastore for-each mirrors (SB-9D drift)", () => {
	it("keeps the item cap and the run's texts equal to domain/shuffle.py", () => {
		expect(DS.MAX_DATASTORE_FOREACH_ITEMS).toBe(Number(rhs(SHUFFLE_PY, "MAX_DATASTORE_FOREACH_ITEMS")))
		expect(DS.DATASTORE_LIST_NOT_IN_FOREACH).toBe(pyString(rhs(SHUFFLE_PY, "DATASTORE_LIST_NOT_IN_FOREACH")))
		expect(DS.DATASTORE_SAME_EVERY_ITEM).toBe(pyString(rhs(SHUFFLE_PY, "DATASTORE_SAME_EVERY_ITEM")))
		const cut = pyString(rhs(SHUFFLE_PY, "DATASTORE_FOREACH_ITEMS_CUT")).replace("{MAX_DATASTORE_FOREACH_ITEMS}", "25")
		expect(DS.DATASTORE_FOREACH_ITEMS_CUT).toBe(cut)
	})

	it("keeps DATASTORE_ITEM_INPUTS equal to the backend's", () => {
		const block = /^DATASTORE_ITEM_INPUTS[^=]*=\s*\{([\s\S]*?)\n\}/m.exec(SHUFFLE_PY)?.[1] ?? ""
		const parsed: Record<string, string[]> = {}
		for (const m of block.matchAll(/DATASTORE_TYPE\["(\w+)"\]:\s*\(([^)]*)\)/g)) parsed[`shuffle_datastore_${m[1]}`] = [...m[2].matchAll(/"(\w+)"/g)].map(x => x[1])
		expect(Object.keys(parsed)).toHaveLength(2)
		expect(parsed).toEqual(DS.DATASTORE_ITEM_INPUTS)
	})

	it("keeps each SB-9 validation message equal to validate.py FIXED_MESSAGES", () => {
		const names: Record<string, string> = {
			LIST_IN_FOREACH: DS.DATASTORE_LIST_IN_FOREACH_TEXT,
			FOREACH_TOO_MANY: DS.DATASTORE_FOREACH_TOO_MANY_TEXT,
			FOREACH_CAPPED: DS.DATASTORE_FOREACH_CAPPED_TEXT,
			FOREACH_ITEM_UNUSED: DS.DATASTORE_FOREACH_ITEM_UNUSED_TEXT
		}
		for (const [name, mine] of Object.entries(names)) {
			const m = new RegExp(String.raw`_shuffle\.DATASTORE_ISSUE_${name}:\s*\(([\s\S]*?)\n\s*\),`).exec(VALIDATE_PY)
			expect(m, name).not.toBeNull()
			expect(mine, name).toBe(pyString(m?.[1] ?? "").replace("{_shuffle.MAX_DATASTORE_FOREACH_ITEMS}", "25"))
		}
		const code = (name: string) => pyString(rhs(SHUFFLE_PY, `DATASTORE_ISSUE_${name}`))
		expect(Object.keys(DS.DATASTORE_FOREACH_ISSUE_TEXTS).sort()).toEqual(Object.keys(names).map(code).sort())
		for (const [name, mine] of Object.entries(names)) expect(DS.DATASTORE_FOREACH_ISSUE_TEXTS[code(name)]).toBe(mine)
	})

	it("keeps the write cap's Not sent text and the dry run's note equal to services/executor.py", () => {
		const limit = rhs(EXECUTOR_PY, "MAX_WRITE_ACTIONS_PER_RUN").trim()
		const prefix = pyString(rhs(SHUFFLE_PY, "NOT_SENT_PREFIX"))
		const cap = pyString(rhs(EXECUTOR_PY, "_WRITE_CAP_NOT_SENT"))
			.replace("{shuffle_rules.NOT_SENT_PREFIX}", prefix)
			.replace("{MAX_WRITE_ACTIONS_PER_RUN}", limit)
		expect(DS.DATASTORE_WRITE_CAP_NOT_SENT).toBe(cap)
		expect(EXECUTOR_PY).toContain(`summary = f"{summary}; each item is one of the run's {MAX_WRITE_ACTIONS_PER_RUN} writes"`)
		expect(DS.DATASTORE_DRY_RUN_WRITE_NOTE).toBe(`; each item is one of the run's ${limit} writes`)
	})
})
