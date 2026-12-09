/**
 * SB-26D: "Read a Shuffle file"'s frontend mirrors stay equal to the backend (parsed from its sources: the input that
 * refuses fetched data, the id's shape, the limits, every fixed text, the browse codes, the issue texts, the block's
 * registry entry), and the pure rules read the files listing, its failures and the block's result as the server sends
 * them, with nothing cut.
 */
import type { GraphNodeLike } from "../datapaths"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import { REFUSES_UNTRUSTED_INPUTS, refusesUntrustedInput } from "../actionDoc"
import { refusedFileId } from "../datapaths"
import * as F from "../shuffleFiles"
import { filesFailure } from "../shuffleFilesBrowse"
import { foreachRefusal, SHUFFLE_RUNS_TYPE } from "../shuffleForeach"
import { parseServerIssues } from "../validationIssues"
import { binaryResult, FILE_A, fileRow, filesAnswer, notActiveResult, notFoundResult, refusal, SHA_A, textResult } from "./fixtures/shuffleFiles"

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

/** One FIXED_MESSAGES entry of validate.py, by its `_shuffle.<NAME>` key: the raw right-hand side. */
function fixedMessage(name: string): string {
	const m = new RegExp(`^\\s*_shuffle\\.${name}:\\s*(.*),\\s*$`, "m").exec(VALIDATE_PY)
	if (!m) throw new Error(`${name} not in FIXED_MESSAGES`)
	return m[1]
}

describe("the backend mirrors (SB-26D drift)", () => {
	it("keeps REFUSES_UNTRUSTED_FILE equal to domain/taint.py FILE_ID_INPUTS", () => {
		const block = /FILE_ID_INPUTS[^=]*=\s*\{([\s\S]*?)\n\}/.exec(TAINT_PY)?.[1] ?? ""
		const parsed: Record<string, string[]> = {}
		for (const m of block.matchAll(/"(\w+)":\s*\[([^\]]*)\]/g)) parsed[m[1]] = [...m[2].matchAll(/"(\w+)"/g)].map(x => x[1])
		expect(Object.keys(parsed)).toHaveLength(1)
		expect(parsed).toEqual(F.REFUSES_UNTRUSTED_FILE)
	})

	it("leaves REFUSES_UNTRUSTED_INPUTS the command-input mirror alone (no file block in it)", () => {
		expect(Object.keys(REFUSES_UNTRUSTED_INPUTS)).not.toContain(F.SHUFFLE_FILE_TYPE)
	})

	it("keeps the block type, the id's shape and the limits equal to domain/shuffle.py", () => {
		expect(pyString(rhs(SHUFFLE_PY, "SHUFFLE_FILE_TYPE"))).toBe(F.SHUFFLE_FILE_TYPE)
		expect(F.FILE_ID_RE.source).toBe(`^${pyRegexSource("SHUFFLE_FILE_ID")}$`)
		expect(rhs(SHUFFLE_PY, "MAX_FILES_LIMIT").trim()).toBe(String(F.MAX_FILES_LIMIT))
		expect(rhs(SHUFFLE_PY, "DEFAULT_FILES_LIMIT").trim()).toBe(String(F.DEFAULT_FILES_LIMIT))
		expect(rhs(SHUFFLE_PY, "MAX_FILE_BLOCKS_PER_RUN").trim()).toBe(String(F.MAX_FILE_BLOCKS_PER_RUN))
		expect(rhs(SHUFFLE_PY, "FILE_TEXT_MAX_BYTES").trim()).toBe("256 * 1024")
		expect(F.FILE_TEXT_MAX_BYTES).toBe(256 * 1024)
		expect(/len\(text\) > 64 or not SHUFFLE_FILE_ID\.fullmatch\(text\)/.test(SHUFFLE_PY)).toBe(true)
		expect(F.FILE_ID_MAX).toBe(64)
	})

	it("keeps every fixed text word for word", () => {
		const names = [
			"FILE_ID_INVALID",
			"FILE_NOT_FOUND",
			"FILE_NOT_ACTIVE",
			"FILE_BINARY_NOTE",
			"FILE_HASH_SKIPPED",
			"FILE_UNTRUSTED_ID",
			"FILES_LIST_REFUSED",
			"FILES_TOO_LARGE",
			"FILES_UNSUPPORTED",
			"FILES_NAMESPACE_INVALID",
			"FILES_RATE_LIMITED",
			"FILES_ORDER_NOTE",
			"FILE_NO_RUN_NOTE"
		] as const
		for (const name of names) expect([name, pyString(rhs(SHUFFLE_PY, name))]).toEqual([name, F[name]])
	})

	it("keeps the browse codes equal to domain/shuffle.py FILES_*_CODE", () => {
		expect(pyString(rhs(SHUFFLE_PY, "FILES_REFUSED_CODE"))).toBe(F.FILE_CODES.refused)
		expect(pyString(rhs(SHUFFLE_PY, "FILES_TOO_LARGE_CODE"))).toBe(F.FILE_CODES.tooLarge)
		expect(pyString(rhs(SHUFFLE_PY, "FILES_UNSUPPORTED_CODE"))).toBe(F.FILE_CODES.unsupported)
		expect(pyString(rhs(SHUFFLE_PY, "FILES_NAMESPACE_CODE"))).toBe(F.FILE_CODES.namespace)
	})

	it("keeps the issue codes and their texts equal to validate.py FIXED_MESSAGES", () => {
		expect(pyString(rhs(SHUFFLE_PY, "FILE_ISSUE_FOREACH"))).toBe(F.FILE_ISSUE_CODES.foreach)
		expect(pyString(rhs(SHUFFLE_PY, "FILE_ISSUE_ID"))).toBe(F.FILE_ISSUE_CODES.id)
		expect(pyString(rhs(SHUFFLE_PY, "FILE_ISSUE_TOO_MANY"))).toBe(F.FILE_ISSUE_CODES.tooMany)
		expect(pyString(fixedMessage("FILE_ISSUE_FOREACH"))).toBe(F.FILE_IN_FOREACH_TEXT)
		expect(F.FILE_ISSUE_TEXTS[F.FILE_ISSUE_CODES.foreach]).toBe(F.FILE_IN_FOREACH_TEXT)
		expect(fixedMessage("FILE_ISSUE_ID")).toBe('_shuffle.FILE_ID_INVALID + "."')
		expect(F.FILE_ISSUE_TEXTS[F.FILE_ISSUE_CODES.id]).toBe(`${F.FILE_ID_INVALID}.`)
		const tooMany = fixedMessage("FILE_ISSUE_TOO_MANY")
		expect(tooMany).toBe('f"A run may hold at most {_shuffle.MAX_FILE_BLOCKS_PER_RUN} Read a Shuffle file blocks."')
		expect(F.FILE_ISSUE_TEXTS[F.FILE_ISSUE_CODES.tooMany]).toBe(`A run may hold at most ${F.MAX_FILE_BLOCKS_PER_RUN} Read a Shuffle file blocks.`)
	})

	it("the file wording of untrusted_command_input carries FILE_UNTRUSTED_ID", () => {
		const text = rhs(VALIDATE_PY, "UNTRUSTED_FILE_INPUT_TEXT")
		expect(text).toContain("_shuffle.FILE_UNTRUSTED_ID")
		expect(/input_name in \(FILE_ID_INPUTS\.get\(node\.type\) or \(\)\)/.test(VALIDATE_PY)).toBe(true)
	})

	it("nodes.py registers the block as read, untrusted, without egress, with carbon:download", () => {
		const start = NODES_PY.indexOf('type="shuffle_file_read"')
		expect(start).toBeGreaterThan(0)
		const def = NODES_PY.substring(start, NODES_PY.indexOf("\n)\n", start))
		expect(def).toContain('icon="carbon:download"')
		expect(def).toContain('risk="read"')
		expect(def).toContain('taint="untrusted"')
		expect(def).toContain("egress=None")
		expect(def).toContain('"file_id"')
		expect(def).toContain("chosen while building the playbook")
	})
})

describe("the file id (SB-26D)", () => {
	it("checks a typed id as the server does, never echoing it", () => {
		const uuid = "0b5e2f8e-3c1d-4a4e-9f2b-6d7c8e9f0a1b"
		expect(F.fileIdProblem(`file_${uuid}`)).toBeNull()
		expect(F.fileIdProblem(uuid)).toBeNull()
		expect(F.fileIdProblem(`file_${uuid.toUpperCase()}`)).toBeNull()
		expect(F.fileIdProblem(`  file_${uuid}  `)).toBeNull()
		expect(F.fileIdProblem("")).toBeNull()
		expect(F.fileIdProblem("   ")).toBeNull()
		expect(F.fileIdProblem("a".repeat(65))).toBe(F.FILE_ID_INVALID)
		expect(F.fileIdProblem("file_x")).toBe(F.FILE_ID_INVALID)
		expect(F.fileIdProblem(`../files/${uuid}`)).toBe(F.FILE_ID_INVALID)
		expect(F.fileIdProblem(`file_${uuid}/content`)).toBe(F.FILE_ID_INVALID)
		expect(F.fileIdProblem("nope")).not.toContain("nope")
	})

	it("is the one input that refuses fetched data, whatever the block's risk", () => {
		expect(F.isFileIdInput("shuffle_file_read", "file_id")).toBe(true)
		expect(F.isFileIdInput("shuffle_file_read", "other")).toBe(false)
		expect(F.isFileIdInput("shuffle_datastore_read", "file_id")).toBe(false)
		expect(F.isFileIdInput(null, "file_id")).toBe(false)
		expect(refusesUntrustedInput("shuffle_file_read", "file_id")).toBe(true)
		expect(refusesUntrustedInput("shuffle_datastore_read", "key")).toBe(true)
		expect(refusesUntrustedInput("virustotal_ioc", "ioc")).toBe(false)
	})

	it("never loops: the server's text; the other refusals are unchanged", () => {
		expect(foreachRefusal("shuffle_file_read", "read")).toBe(F.FILE_IN_FOREACH_TEXT)
		expect(foreachRefusal("virustotal_ioc", "read")).toBeNull()
		expect(foreachRefusal(SHUFFLE_RUNS_TYPE, "read")).not.toBe(F.FILE_IN_FOREACH_TEXT)
	})

	it("refusedFileId lists the id bound to fetched data, never a typed one", () => {
		const vt: GraphNodeLike = { id: "vt", data: { def: { type: "virustotal_ioc", inputs: [], taint: "untrusted" }, bindings: {} } }
		const def = { type: "shuffle_file_read", inputs: [{ name: "file_id", label: "Shuffle file", kind: "entity" as const, required: true }] }
		const bound: GraphNodeLike = { id: "f", data: { def, bindings: { file_id: { node: "vt", path: "id" } } } }
		const typed: GraphNodeLike = { id: "f", data: { def, bindings: { file_id: FILE_A } } }
		const rows = refusedFileId(bound, [bound, vt], id => (id === "vt" ? "virustotal_reputation_1" : id))
		expect(rows.map(r => [r.input, r.origin.name])).toEqual([["file_id", "virustotal_reputation_1"]])
		expect(refusedFileId(typed, [typed, vt], id => id)).toEqual([])
		expect(refusedFileId(vt, [vt], id => id)).toEqual([])
	})

	it("keeps the four issue codes on the block and its input, with the server's text", () => {
		const issues = parseServerIssues([
			{ code: "untrusted_command_input", message: `This input would take fetched, untrusted data (from vt) — the run would be refused. ${F.FILE_UNTRUSTED_ID}.`, severity: "error", node_id: "f", input: "file_id" },
			{ code: F.FILE_ISSUE_CODES.id, message: F.FILE_ISSUE_TEXTS[F.FILE_ISSUE_CODES.id], severity: "error", node_id: "f", input: "file_id" },
			{ code: F.FILE_ISSUE_CODES.foreach, message: F.FILE_IN_FOREACH_TEXT, severity: "error", node_id: "f" },
			{ code: F.FILE_ISSUE_CODES.tooMany, message: F.FILE_ISSUE_TEXTS[F.FILE_ISSUE_CODES.tooMany], severity: "error", node_id: "f" }
		])
		expect(issues.map(i => [i.code, i.node_id, i.input])).toEqual([
			["untrusted_command_input", "f", "file_id"],
			[F.FILE_ISSUE_CODES.id, "f", "file_id"],
			[F.FILE_ISSUE_CODES.foreach, "f", null],
			[F.FILE_ISSUE_CODES.tooMany, "f", null]
		])
		expect(issues[0].message).toContain(F.FILE_UNTRUSTED_ID)
	})
})

describe("the files listing (SB-26D)", () => {
	it("reads the answer defensively: rows without an id dropped, counts whole numbers or 0", () => {
		const v = F.filesView({ files: [fileRow(), "x", { filename: "no id" }, null, fileRow({ id: "file_2" })], listed: -3, dropped: 1.5, inactive: 2, namespaces: ["a", 3, "Rapports-été"] })
		expect(v.rows.map(r => r.id)).toEqual([FILE_A, "file_2"])
		expect(v.count).toBe(2)
		expect([v.listed, v.dropped, v.inactive]).toEqual([0, 0, 2])
		expect(v.namespaces).toEqual(["a", "Rapports-été"])
		expect(F.filesView(null).rows).toEqual([])
		expect(F.filesView(null).limit).toBe(F.DEFAULT_FILES_LIMIT)
	})

	it("words a row: size short and exact, local and UTC times, workflow name else id, status as icon and word", () => {
		const view = F.filesView(filesAnswer().data)
		const [a, b] = view.rows.map(F.fileRowView)
		expect(a.size).toEqual({ short: "1.2 KB", exact: "1,234 bytes" })
		expect(b.size).toEqual({ short: "200 bytes", exact: "200 bytes" })
		expect(a.created?.utc).toBe("2026-11-30T10:00:00.000Z")
		expect(a.created?.local).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/)
		expect(a.workflowText).toBe("Weekly export")
		expect(b.workflowText).toBe("wf-9")
		expect(a.status).toEqual({ word: "Active", icon: "carbon:checkmark-outline", tone: "success" })
		expect(b.status.word).toBe("Uploading")
		expect([a.usable, a.problem]).toEqual([true, null])
		expect([b.usable, b.problem]).toEqual([false, F.NOT_PICKABLE])
		expect(a.sha256).toBe(SHA_A)
		expect(F.fileStatusView("DELETED").word).toBe("Deleted")
		expect(F.fileStatusView("weird").word).toBe("Unknown status")
		expect(F.humanBytes(5 * 1024 * 1024)).toEqual({ short: "5.0 MB", exact: "5,242,880 bytes" })
		expect(F.humanBytes(1)).toEqual({ short: "1 byte", exact: "1 byte" })
	})

	it("the footer: shown of listed, the skipped label exactly, deleted ones, the note; never 'not this organization's'", () => {
		const lines = F.filesFooter({ listed: 30, count: 20, dropped: 3, inactive: 2, note: F.FILES_ORDER_NOTE })
		expect(lines).toEqual(["20 of 30 files shown", `${F.SKIPPED_LABEL}: 3`, "2 deleted, not shown", F.FILES_ORDER_NOTE])
		expect(F.SKIPPED_LABEL).toBe("Skipped (another organization's, malformed or repeated)")
		expect(lines.join(" ")).not.toContain("not this organization's")
		expect(F.filesFooter({ listed: 1, count: 1, dropped: 0, inactive: 0, note: null })).toEqual(["1 of 1 file shown"])
	})

	it("says how many more, and Load more steps up to 50", () => {
		expect(F.filesMoreText({ listed: 30, count: 20, more: true })).toBe("10 more")
		expect(F.filesMoreText({ listed: 2, count: 2, more: false })).toBeNull()
		expect(F.nextFilesLimit(20)).toBe(40)
		expect(F.nextFilesLimit(40)).toBe(50)
		expect(F.nextFilesLimit(50)).toBe(50)
		expect(F.nextFilesLimit(Number.NaN)).toBe(40)
	})
})

describe("filesFailure (SB-26D)", () => {
	it("a shared org: SB-1D's text, no retry", () => {
		const f = filesFailure(refusal(409, { success: false, message: "This customer's Shuffle organization is shared with other customers, so CoPilot won't use it for this customer", code: "shuffle_org_shared" }))
		expect(f.kind).toBe("shared")
		expect(f.retryable).toBe(false)
		expect(f.message).toContain("shared with other customers")
	})

	it("no Shuffle: calm, no retry; an unconfirmed org: retryable", () => {
		const none = filesFailure(refusal(409, { success: false, message: "No Shuffle for this customer", code: "no_shuffle" }))
		expect([none.kind, none.retryable, none.message]).toEqual(["no_shuffle", false, "No Shuffle for this customer"])
		const unc = filesFailure(refusal(502, { success: false, message: "Shuffle couldn't confirm", code: "shuffle_org_unconfirmed" }))
		expect([unc.kind, unc.retryable]).toEqual(["unconfirmed", true])
	})

	it("a rate limit: the wait from retry_after_seconds, else Retry-After, else 30 s", () => {
		const a = filesFailure(refusal(503, { success: false, message: F.FILES_RATE_LIMITED, code: "shuffle_rate_limited", retry_after_seconds: 12 }))
		expect([a.kind, a.retryAfterSeconds, a.message]).toEqual(["rate_limited", 12, F.FILES_RATE_LIMITED])
		const b = filesFailure(refusal(429, { success: false, message: "slow down" }, { "retry-after": "7" }))
		expect([b.kind, b.retryAfterSeconds]).toEqual(["rate_limited", 7])
		const c = filesFailure(refusal(429, { success: false, code: "shuffle_rate_limited" }))
		expect([c.retryAfterSeconds, c.message]).toEqual([30, F.FILES_RATE_LIMITED])
	})

	it("the route's own codes, each with the server's text", () => {
		const refused = filesFailure(refusal(502, { success: false, message: F.FILES_LIST_REFUSED, code: "shuffle_files_refused" }))
		expect([refused.kind, refused.retryable, refused.message]).toEqual(["refused", true, F.FILES_LIST_REFUSED])
		const big = filesFailure(refusal(502, { success: false, message: F.FILES_TOO_LARGE, code: "shuffle_files_too_large" }))
		expect([big.kind, big.retryable]).toEqual(["too_large", false])
		const old = filesFailure(refusal(502, { success: false, message: F.FILES_UNSUPPORTED, code: "shuffle_files_unsupported" }))
		expect([old.kind, old.retryable]).toEqual(["unsupported", false])
		const ns = filesFailure(refusal(400, { success: false, message: F.FILES_NAMESPACE_INVALID, code: "shuffle_files_namespace_invalid" }))
		expect([ns.kind, ns.retryable, ns.message]).toEqual(["namespace", false, F.FILES_NAMESPACE_INVALID])
		const cust = filesFailure(refusal(403, { success: false, message: "You can't use this customer", code: "customer_refused" }))
		expect([cust.kind, cust.retryable]).toEqual(["customer", false])
		const other = filesFailure(refusal(502, { success: false, message: "Shuffle failed", code: "shuffle_failed" }))
		expect([other.kind, other.retryable, other.message]).toEqual(["failed", true, "Shuffle failed"])
	})

	it("reads message before detail, and falls back to a fixed text", () => {
		expect(filesFailure(refusal(502, { message: "the message", detail: "the detail", code: "shuffle_failed" })).message).toBe("the message")
		expect(filesFailure(refusal(502, { detail: "the detail" })).message).toBe("the detail")
		expect(filesFailure(refusal(502, { code: "shuffle_files_refused" })).message).toBe(F.FILES_LIST_REFUSED)
		expect(filesFailure(new Error("network")).kind).toBe("failed")
	})
})

describe("fileResultView (SB-26D)", () => {
	it("a UTF-8 text file: details, the run note, the content whole, its encoding, matching hashes", () => {
		const v = F.fileResultView(textResult())
		expect(v.found).toBe(true)
		expect(v.notFound).toBeNull()
		expect(v.content).toEqual({ kind: "text", text: "host,score\nwin-01,7\n", encodingTag: "UTF-8", lossy: false, truncated: false, empty: false })
		expect(v.matches).toBe(true)
		expect(v.runNote).toBe(F.FILE_NO_RUN_NOTE)
		const labels = v.rows.map(r => r.label)
		expect(labels).toEqual(expect.arrayContaining(["File id", "Name", "Namespace", "Content type", "Size (Shuffle's record)", "Bytes CoPilot read", "Created", "Updated", "Made by workflow", "Shuffle's SHA-256"]))
		expect(v.rows.find(r => r.key === "created_at")?.utc).toBe("2026-11-30T10:00:00.000Z")
		expect(v.status?.word).toBe("Active")
	})

	it("lossy, UTF-16, truncated and empty text", () => {
		const lossy = F.fileResultView(textResult({ content: "a�b", content_lossy: true }))
		expect(lossy.content).toMatchObject({ kind: "text", lossy: true })
		const u16 = F.fileResultView(textResult({ content_encoding: "utf-16" }))
		expect(u16.content).toMatchObject({ encodingTag: "UTF-16" })
		const big = "x".repeat(300 * 1024)
		const cut = F.fileResultView(textResult({ content: big, content_truncated: true }))
		expect(cut.content).toMatchObject({ kind: "text", truncated: true })
		expect(cut.content?.kind === "text" && cut.content.text.length).toBe(big.length)
		const empty = F.fileResultView(textResult({ content: "", bytes_read: 0 }))
		expect(empty.content).toMatchObject({ kind: "text", empty: true })
	})

	it("not text: no content, the reason, the size, the SHA-256 and whether it matches", () => {
		const v = F.fileResultView(binaryResult())
		expect(v.content).toEqual({ kind: "binary", reason: F.FILE_BINARY_NOTE, size: { short: "4.0 KB", exact: "4,096 bytes", atLeast: false }, partialRead: null, sha256: "b".repeat(64), hashSkippedReason: null })
		expect(v.matches).toBe(false)
		expect(F.fileResultView(binaryResult({ sha256_matches: true })).matches).toBe(true)
	})

	it("a partial hash: no SHA-256, the reason it was skipped, no match either way", () => {
		const v = F.fileResultView(binaryResult({ sha256: null, hash_complete: false, sha256_matches: null, hash_skipped_reason: F.FILE_HASH_SKIPPED }))
		expect(v.content).toMatchObject({ kind: "binary", sha256: null, hashSkippedReason: F.FILE_HASH_SKIPPED })
		expect(v.matches).toBeNull()
	})

	it("a size Shuffle recorded wrong names both figures", () => {
		const v = F.fileResultView(textResult({ size: 10, bytes_read: 21, size_mismatch: true }))
		expect(v.sizeMismatch).toBe("Shuffle's record says 10 bytes; CoPilot read 21 bytes")
		expect(F.fileResultView(textResult()).sizeMismatch).toBeNull()
	})

	it("found: false is 'No such file'; a file not active says why its content was not read", () => {
		const nf = F.fileResultView(notFoundResult())
		expect([nf.found, nf.notFound, nf.content]).toEqual([false, F.NO_SUCH_FILE, null])
		expect(F.NO_SUCH_FILE).toBe("No such file in this customer's Shuffle organization")
		const na = F.fileResultView(notActiveResult())
		expect(na.content).toEqual({ kind: "unread", reason: F.FILE_NOT_ACTIVE })
		expect(na.status?.word).toBe("Deleted")
		expect(F.fileResultView(null).found).toBe(false)
	})

	it("only a result that says `found` is a file read's: a dry run, a skipped block and a failure path are not", () => {
		expect(F.isFileReadResult(textResult())).toBe(true)
		expect(F.isFileReadResult(notFoundResult())).toBe(true)
		expect(F.isFileReadResult({ resolved_inputs: { file_id: "x" }, dry_run: true })).toBe(false)
		expect(F.isFileReadResult({ dry_run: true, failure_path: true })).toBe(false)
		expect(F.isFileReadResult({ ...textResult(), dry_run: true })).toBe(false)
		expect(F.isFileReadResult(null)).toBe(false)
		expect(F.isFileReadResult(undefined)).toBe(false)
	})

	it("fileSizeView mirrors the server's file_size_text", () => {
		// the whole file read: the bytes read
		expect(F.fileSizeView(10, 21, true)).toMatchObject({ exact: "21 bytes", atLeast: false })
		// stopped early: Shuffle's record when the bytes read don't exceed it
		expect(F.fileSizeView(104857600, 266240, false)).toMatchObject({ exact: "104,857,600 bytes", atLeast: false })
		// stopped early with no record, or a record the bytes read exceed: at least the larger
		expect(F.fileSizeView(null, 266240, false)).toMatchObject({ exact: "266,240 bytes", atLeast: true })
		expect(F.fileSizeView(100, 266240, false)).toMatchObject({ exact: "266,240 bytes", atLeast: true })
		expect(F.fileSizeView(null, null, false)).toBeNull()
	})

	it("a binary read that stopped early: Shuffle's size, and how much CoPilot read", () => {
		const v = F.fileResultView(
			binaryResult({ size: 104857600, bytes_read: 266240, sha256: null, hash_complete: false, sha256_matches: null, hash_skipped_reason: F.FILE_HASH_SKIPPED })
		)
		expect(v.content).toMatchObject({
			kind: "binary",
			size: { exact: "104,857,600 bytes", atLeast: false },
			partialRead: "CoPilot read only the first 266,240 bytes"
		})
	})

	it("the builder's new words", () => {
		expect(F.ONLY_NEWEST_TEXT).toBe("Only the 50 newest are shown: choose a namespace to narrow the list, or type the file's id")
		expect(F.NO_FILES_IN_NAMESPACE_TEXT).toBe("No file in this namespace")
		expect(F.SHA_MATCHES_TEXT).toBe("SHA-256 matches Shuffle's record")
		expect(F.SHA_DIFFERS_TEXT).toBe("SHA-256 differs from Shuffle's record")
	})
})
