/**
 * SB-10D: the frontend mirrors of SB-10 stay equal to the backend (parsed from domain/shuffle.py and domain/validate.py:
 * the two fixed texts, the secret-name pattern, the separators and the scan window, the issue code and the drift text),
 * the inspector warns that a write's typed key or category named like a secret will be refused (never a read's or a
 * delete's), and the pure readers take a hidden value from the server's own flag only.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { computeTaint, declaredOutputs } from "../datapaths"
import DatastoreFieldNotes from "../DatastoreFieldNotes.vue"
import { SHUFFLE_DATASTORE_TYPE, shuffleDatastoreView } from "../shuffle"
import * as DS from "../shuffleDatastore"
import { datastoreReadDef, datastoreSnapshot, hiddenEntry, hiddenSnapshot, VALUE_HIDDEN_REASON } from "./fixtures/shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const BACKEND = join(__dirname, "../../../../../backend/app/playbooks")
const SHUFFLE_PY = readFileSync(join(BACKEND, "domain/shuffle.py"), "utf8").replace(/\r\n/g, "\n")
const VALIDATE_PY = readFileSync(join(BACKEND, "domain/validate.py"), "utf8").replace(/\r\n/g, "\n")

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

const SECRET_SRC = pyRegexSource("SECRET_NAME")
const SEPARATORS_SRC = pyRegexSource("_NAME_SEPARATORS")
const SCAN_MAX = Number(rhs(SHUFFLE_PY, "_TOKEN_SCAN_MAX").trim())

/** The backend's datastore_secret_named on one name, its own regexes compiled here (Python slices code points). */
function backendSecretNamed(name: string): boolean {
	const secret = new RegExp(SECRET_SRC.replace(/^\(\?i\)/, ""), "i")
	const head = Array.from(name).slice(0, SCAN_MAX).join("") // rb-allow-slice: a test's scan window
	return secret.test(head.replace(new RegExp(SEPARATORS_SRC, "g"), "_"))
}

const CORPUS: string[] = (() => {
	const out: string[] = [""]
	for (let c = 0; c < 0x80; c++) out.push(String.fromCharCode(c))
	out.push("api_token", "api-token", "API.Key", "jira.api.key", "apikey", "api key", "private.key", "privatekey", "private-key")
	out.push("copilot_tokens", "passphrase", "credentials", "PASSWD", "my.secret", "isolated:WIN-01", "seen:abc", "copilot", "tökén")
	out.push("töken", "pass​word", "to_ken", "to-ken", "s3cret", "keyapi", "api__key", "api.-key", "a@token", "ſecret")
	out.push(`${"a".repeat(250)}token`, `${"a".repeat(251)}token`, `${"a".repeat(260)}token`, `${"\u{1F600}".repeat(200)}token`)
	out.push(`${"\u{1F600}".repeat(252)}token`, `${"é".repeat(250)}secret`)
	return out
})()

describe("the SB-10 mirrors (SB-10D drift)", () => {
	it("keeps the two fixed texts word for word", () => {
		expect(DS.DATASTORE_VALUE_HIDDEN).toBe(pyString(rhs(SHUFFLE_PY, "DATASTORE_VALUE_HIDDEN")))
		expect(DS.DATASTORE_SECRET_NAME).toBe(pyString(rhs(SHUFFLE_PY, "DATASTORE_SECRET_NAME")))
		expect(VALUE_HIDDEN_REASON).toBe(DS.DATASTORE_VALUE_HIDDEN)
	})

	it("keeps the secret-name pattern, the separators and the scan window", () => {
		expect(SECRET_SRC.startsWith("(?i)")).toBe(true)
		expect(DS.DATASTORE_SECRET_NAME_RE.source).toBe(SECRET_SRC.replace(/^\(\?i\)/, ""))
		expect(DS.DATASTORE_SECRET_NAME_RE.flags).toContain("i")
		expect(DS.DATASTORE_NAME_SEPARATORS_RE.source).toBe(SEPARATORS_SRC)
		expect(DS.SECRET_NAME_SCAN_MAX).toBe(SCAN_MAX)
		expect(SCAN_MAX).toBe(256)
	})

	it("decides every name of the corpus as the backend's rule does", () => {
		for (const name of CORPUS) expect(DS.datastoreSecretNamed(name), JSON.stringify(name)).toBe(backendSecretNamed(name))
		// the window counts code points, as Python does: 200 emoji then "token" is inside it
		expect(DS.datastoreSecretNamed(`${"\u{1F600}".repeat(200)}token`)).toBe(true)
		expect(DS.datastoreSecretNamed(`${"a".repeat(251)}token`)).toBe(true)
		expect(DS.datastoreSecretNamed(`${"a".repeat(252)}token`)).toBe(false)
		expect(DS.datastoreSecretNamed(null)).toBe(false)
		expect(DS.datastoreSecretNamed(12)).toBe(false)
	})

	it("maps the issue code to the fixed text and lists it", () => {
		expect(rhs(SHUFFLE_PY, "DATASTORE_ISSUE_SECRET_NAME").trim()).toBe("\"shuffle_datastore_secret_name\"")
		expect(VALIDATE_PY).toContain("_shuffle.DATASTORE_ISSUE_SECRET_NAME: _shuffle.DATASTORE_SECRET_NAME + \".\"")
		expect(VALIDATE_PY).toMatch(/_DATASTORE_CATEGORY_CODES[\s\S]*?_shuffle\.DATASTORE_SECRET_NAME: _shuffle\.DATASTORE_ISSUE_SECRET_NAME/)
		expect(VALIDATE_PY).toContain("store = node_type == _shuffle.DATASTORE_TYPE[\"write\"]")
		expect(DS.DATASTORE_ISSUE_CODES).toContain("shuffle_datastore_secret_name")
	})

	it("keeps the drift text's shape and the size wording", () => {
		expect(SHUFFLE_PY).toContain("value hidden (ref {ref}, {size_text})")
		expect(SHUFFLE_PY).toContain(`"${DS.HIDDEN_SIZE_NOT_RECORDED}"`)
		expect(SHUFFLE_PY).toContain("\"value_redacted\": True")
		expect(SHUFFLE_PY).toContain("\"value_redacted_reason\": DATASTORE_VALUE_HIDDEN")
	})
})

describe("the write-side rule (SB-10D)", () => {
	const W = DS.DATASTORE_SECRET_NAME

	it("refuses a write's key named like a secret, whatever its separators", () => {
		for (const key of ["api_token", "api-token", "jira.api.key", "Graph.Access.Token", "db:password", "private@key"])
			expect(DS.keyProblem(key, undefined, true, true), key).toBe(W)
	})

	it("never says so for a delete or a read", () => {
		expect(DS.keyProblem("api_token", undefined, true, false)).toBe(DS.DATASTORE_WRITE_KEY_INVALID)
		expect(DS.keyProblem("api-token", undefined, true, false)).toBeNull()
		expect(DS.keyProblem("jira.api.key", undefined, true, false)).toBeNull()
		for (const key of ["api_token", "api-token", "jira.api.key"]) expect(DS.keyProblem(key, undefined, false), key).toBeNull()
	})

	it("checks in the backend's order", () => {
		// the _<category> suffix comes first
		expect(DS.keyProblem("token_copilot", undefined, true, true)).toBe(DS.DATASTORE_KEY_INVALID)
		// a key that looks like a secret value is the shape problem
		expect(DS.keyProblem("AKIAABCDEFGHIJKLMNOP", undefined, true, true)).toBe(DS.DATASTORE_KEY_INVALID)
		// the secret name comes before the underscore rule
		expect(DS.keyProblem("my_token", undefined, true, true)).toBe(W)
		expect(DS.keyProblem("my_host", undefined, true, true)).toBe(DS.DATASTORE_WRITE_KEY_INVALID)
		expect(DS.keyProblem("isolated:WIN-01", undefined, true, true)).toBeNull()
	})

	it("refuses a write's category named like a secret only", () => {
		expect(DS.categoryProblem("copilot_tokens", true, true)).toBe(W)
		expect(DS.categoryProblem("Copilot_API.Key", true, true)).toBe(W)
		expect(DS.categoryProblem("copilot_tokens", true, false)).toBeNull()
		expect(DS.categoryProblem("copilot_tokens", false)).toBeNull()
		// a write's other category rules come first
		expect(DS.categoryProblem("tokens", true, true)).toBe(DS.DATASTORE_CATEGORY_REFUSED)
		expect(DS.categoryProblem("copilot_", true, true)).toBe(DS.DATASTORE_CATEGORY_SHAPE)
		expect(DS.categoryProblem("copilot_hosts", true, true)).toBeNull()
		expect(DS.categoryCheck("copilot_tokens", true, true).category).toBeNull()
	})

	it("warns under a write's key or category, never a read's or a delete's", () => {
		const notes = (type: string, input: string, bindings: Record<string, unknown>) => DS.datastoreFieldNotes(type, input, bindings).warnings
		expect(notes(SHUFFLE_DATASTORE_TYPE.write, "key", { key: "api-token" })).toEqual([W])
		expect(notes(SHUFFLE_DATASTORE_TYPE.write, "key", { key: "jira.api.key" })).toEqual([W])
		expect(notes(SHUFFLE_DATASTORE_TYPE.delete, "key", { key: "api-token" })).toEqual([])
		expect(notes(SHUFFLE_DATASTORE_TYPE.read, "key", { key: "api-token" })).toEqual([])
		expect(notes(SHUFFLE_DATASTORE_TYPE.write, "category", { category: "copilot_tokens" })).toEqual([W])
		expect(notes(SHUFFLE_DATASTORE_TYPE.delete, "category", { category: "copilot_tokens" })).toEqual([])
		expect(notes(SHUFFLE_DATASTORE_TYPE.read, "category", { category: "copilot_tokens" })).toEqual([])
		// a key bound to an entity isn't known yet: only "checked when the block runs"
		const bound = DS.datastoreFieldNotes(SHUFFLE_DATASTORE_TYPE.write, "key", { key: { entity: "host" } })
		expect(bound.warnings).toEqual([])
		expect(bound.boundNote).toBe(DS.BOUND_NOTE)
	})

	it("shows the warning in the inspector's notes, as text", () => {
		const w = mount(DatastoreFieldNotes, { props: { nodeType: SHUFFLE_DATASTORE_TYPE.write, inputName: "key", bindings: { key: "api-token" } } })
		expect(w.find("[data-test=ds-warning]").text()).toBe(W)
		const read = mount(DatastoreFieldNotes, { props: { nodeType: SHUFFLE_DATASTORE_TYPE.read, inputName: "key", bindings: { key: "api-token" } } })
		expect(read.find("[data-test=ds-warning]").exists()).toBe(false)
	})
})

describe("the hidden-value readers (SB-10D)", () => {
	it("reads only the server's own flag", () => {
		expect(DS.hiddenDatastoreValue(hiddenEntry())).toEqual({ reason: VALUE_HIDDEN_REASON, bytes: 1234, sizeText: "1,234 bytes" })
		expect(DS.hiddenDatastoreValue({ key: "graph_access_token", value: "x" })).toBeNull()
		expect(DS.hiddenDatastoreValue(hiddenEntry({ value_redacted: "true" }))).toBeNull()
		expect(DS.hiddenDatastoreValue([hiddenEntry()])).toBeNull()
		expect(DS.hiddenDatastoreValue(null)).toBeNull()
		expect(DS.hiddenDatastoreValue("[REDACTED]")).toBeNull()
		// a real value is never hidden, flag or not, and the record never words the reason
		expect(DS.hiddenDatastoreValue(hiddenEntry({ value: "evil.example" }))).toBeNull()
		expect(DS.hiddenDatastoreValue(hiddenEntry({ value_redacted_reason: "approved by SOC lead" }))?.reason).toBe(DS.DATASTORE_VALUE_HIDDEN)
	})

	it("mirrors the backend's marker", () => {
		expect(DS.DATASTORE_REDACTED).toBe(pyString(rhs(SHUFFLE_PY, "REDACTED")))
	})

	it("knows where a datastore block's output holds an entry", () => {
		for (const ok of [[], ["items", 0], ["items", 12], ["runs", 3, "result"], ["runs", 0, "result", "items", 4]]) {
			expect(DS.isDatastoreEntryPath(ok)).toBe(true)
		}
		for (const no of [
			["value_json"],
			["items"],
			["items", "0"],
			["items", -1],
			["items", 0, "value_json"],
			["runs", 0],
			["runs", 0, "result", "value_json"],
			["runs", "0", "result"],
			["results", 0],
			["a", "items", 0]
		]) {
			expect(DS.isDatastoreEntryPath(no)).toBe(false)
		}
	})

	it("falls back to the fixed reason and an unrecorded size", () => {
		const bare = DS.hiddenDatastoreValue({ value: "[REDACTED]", value_redacted: true, value_redacted_reason: " ", value_bytes: -1 })
		expect(bare).toEqual({ reason: DS.DATASTORE_VALUE_HIDDEN, bytes: null, sizeText: "size not recorded" })
		expect(DS.hiddenDatastoreValue(hiddenEntry({ value_bytes: 1.5 }))?.sizeText).toBe("size not recorded")
		expect(DS.hiddenDatastoreValue(hiddenEntry({ value_bytes: 0 }))?.sizeText).toBe("0 bytes")
	})

	it("gives a hidden snapshot no preview and no caption", () => {
		const view = shuffleDatastoreView({ target_snapshot: hiddenSnapshot({ value_preview_truncated: true }) })
		expect(view?.valueHidden).toBe(true)
		expect(view?.hiddenReason).toBe(VALUE_HIDDEN_REASON)
		expect(view?.preview).toBeNull()
		expect(view?.previewTruncated).toBe(false)
		expect(view?.previewCaption).toBeNull()
		expect(view?.sizeText).toBe("1,234 bytes")
		expect(view?.key).toBe("graph_access_token")
		const plain = shuffleDatastoreView({ target_snapshot: datastoreSnapshot() })
		expect(plain?.valueHidden).toBe(false)
		expect(plain?.hiddenReason).toBeNull()
		expect(plain?.preview).toContain("playbook")
		// a flag that isn't exactly true hides nothing
		expect(shuffleDatastoreView({ target_snapshot: datastoreSnapshot({ value_redacted: "true" }) })?.valueHidden).toBe(false)
		expect(shuffleDatastoreView({ target_snapshot: hiddenSnapshot({ value_redacted_reason: 3 }) })?.hiddenReason).toBeNull()
	})
})

describe("the read's datapaths (SB-10D)", () => {
	it("offers the size, the flag and the reason, each optional, on the read and its items", () => {
		const leaves = declaredOutputs(datastoreReadDef())
		const byPath = new Map(leaves.map(l => [l.path, l]))
		expect(byPath.get("value_bytes")?.type).toBe("number")
		expect(byPath.get("value_redacted")?.type).toBe("boolean")
		expect(byPath.get("value_redacted_reason")?.type).toBe("string")
		expect(byPath.get("items")?.itemFields).toEqual(expect.arrayContaining(["value_bytes", "value_redacted", "value_redacted_reason"]))
		const valueFields = (datastoreReadDef().outputs ?? []).filter(o => o.path.startsWith("value_"))
		expect(valueFields.map(o => o.path)).toEqual(["value_json", "value_truncated", "value_bytes", "value_redacted", "value_redacted_reason"])
		expect(valueFields.every(o => o.optional === true)).toBe(true)
	})

	it("marks the read untrusted, so every one of them is", () => {
		const def = datastoreReadDef()
		const t = computeTaint([{ id: "r1", data: { def, bindings: {} } }])
		expect(t.r1).toBe(true)
	})
})
