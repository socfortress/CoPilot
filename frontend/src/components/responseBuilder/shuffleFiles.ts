// SB-26D: "Read a Shuffle file" in the builder, as pure functions: no Vue, no I/O. The backend (SB-26) has one block,
// `shuffle_file_read`, that reads one of the customer's Shuffle files chosen while building the playbook, and one GET
// route, /playbooks/shuffle/files, that lists the org's files so one can be picked. These mirror the server's rules
// (which input refuses fetched data, the id's shape, the for-each refusal, the limits), read its answers defensively and
// word each row and result. Every string from Shuffle is untrusted: the caller shows it through mustache and
// visibleText, never as markup, and never cuts it (the server's own flags say when it cut something).
//
// Imports only blockView and untrustedText, so catalog.ts, shuffleForeach.ts, datapaths.ts, actionDoc.ts and
// BindingField.vue can import it without a cycle (the failure reading lives in shuffleFilesBrowse.ts).
import type { StatusView } from "./blockView"
import { clockText } from "./blockView"
import { hasHiddenChars } from "./untrustedText"

// interim: mirrors domain/shuffle.py SHUFFLE_FILE_TYPE
export const SHUFFLE_FILE_TYPE = "shuffle_file_read"

/** Whether a block type is "Read a Shuffle file". */
export function isShuffleFileType(type: unknown): boolean {
	return type === SHUFFLE_FILE_TYPE
}

// interim: mirrors domain/taint.py FILE_ID_INPUTS (the input that picks which Shuffle file is read: never fetched data,
// since Shuffle doesn't scope a file id to an organization; SB-26B: but for a Shuffle block's own output, datapaths.ts
// fileIdShuffleSource). Kept apart from REFUSES_UNTRUSTED_INPUTS (command inputs)
// and REFUSES_UNTRUSTED_DATASTORE (the datastore's key and category); the drift spec reads taint.py.
export const REFUSES_UNTRUSTED_FILE: Readonly<Record<string, readonly string[]>> = {
	shuffle_file_read: ["file_id"]
}

/** Whether the engine refuses this input of `nodeType` bound to fetched data (a Shuffle file's id). */
export function isFileIdInput(nodeType: unknown, inputName: unknown): boolean {
	if (typeof nodeType !== "string" || typeof inputName !== "string") return false
	const list = Object.hasOwn(REFUSES_UNTRUSTED_FILE, nodeType) ? REFUSES_UNTRUSTED_FILE[nodeType] : undefined
	return !!list && list.includes(inputName)
}

// interim: mirrors domain/shuffle.py SHUFFLE_FILE_ID (`file_` and a UUID, or a bare UUID), checked whole
export const FILE_ID_RE = /^(?:file_)?[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}$/
/** The longest id the server accepts (domain/shuffle.py file_id: more than 64 characters is refused). */
export const FILE_ID_MAX = 64

// interim: mirrors domain/shuffle.py MAX_FILES_LIMIT, DEFAULT_FILES_LIMIT, MAX_FILE_BLOCKS_PER_RUN, FILE_TEXT_MAX_BYTES
export const MAX_FILES_LIMIT = 50
export const DEFAULT_FILES_LIMIT = 20
export const MAX_FILE_BLOCKS_PER_RUN = 5
export const FILE_TEXT_MAX_BYTES = 256 * 1024
/** How much more a "Load more" asks for (the listing is not paged: a larger limit, up to MAX_FILES_LIMIT). */
export const FILES_LIMIT_STEP = 20
/** The page sizes the browser offers. */
export const FILES_LIMIT_CHOICES: readonly number[] = [10, 20, 50]

// interim: the backend's fixed texts (domain/shuffle.py), word for word; the drift spec checks each one. Fallbacks only:
// the server's own `message` / `note` / reason always wins where it sends one.
export const FILE_ID_INVALID = "A Shuffle file id is file_ followed by a UUID, as Shuffle shows it; nothing was read"
export const FILE_NOT_FOUND = "No such file in this customer's Shuffle organization; nothing was read"
export const FILE_NOT_ACTIVE = "This Shuffle file is not active (deleted or not yet uploaded), so its content was not read"
export const FILE_BINARY_NOTE =
	"Not readable as text (it is not UTF-8 or UTF-16 text, or it holds NUL bytes): its content is never shown, only its size and SHA-256"
export const FILE_HASH_SKIPPED = "The file is larger than 16 MB, so its SHA-256 was not computed"
export const FILE_UNTRUSTED_ID =
	"A Shuffle file must be chosen while building the playbook (picked from the files list or typed) or come straight from a Shuffle block that runs earlier in this playbook: other fetched data can't choose which file is read"
/** SB-26B: why a Shuffle block the file id is bound straight to still can't give it (domain/shuffle.py, word for word). */
export const FILE_SHUFFLE_SOURCE_FED =
	"This Shuffle block can't give the file id: fetched data reaches its own inputs and could choose the id it returns. Bind those inputs to typed values or alert entities, or type the file id"
export const FILE_SHUFFLE_SOURCE_LOOPED =
	"This Shuffle block can't give the file id while it, or this file read, runs once per item. Read the id from a Shuffle block that runs once, or type it"
/** SB-26B: the engine's refusal when the Shuffle block that gives the file id ran but did not end ok (domain/shuffle.py). */
export const FILE_ID_SOURCE_REFUSED =
	"The Shuffle block that gives the file id did not finish with a result in this run (it failed or found nothing); nothing was read"
export const FILES_LIST_REFUSED =
	"Shuffle refused to list this organization's files: CoPilot's Shuffle key was rejected, or its user is not an admin of the organization"
export const FILES_TOO_LARGE = "Shuffle's file list for this organization is too large for CoPilot to read"
export const FILES_UNSUPPORTED = "This Shuffle has no files API; a newer Shuffle lists them"
export const FILES_NAMESPACE_INVALID = "A namespace is 1 to 128 characters, with no hidden, reordering or control characters"
export const FILES_RATE_LIMITED = "Shuffle is rate-limiting this organization; its files were not listed"
export const FILES_ORDER_NOTE = "Newest first, as CoPilot sorted what Shuffle listed; Shuffle lists every file of the organization at once"
export const FILE_NO_RUN_NOTE = "Shuffle does not record which run made a file, only its workflow"

// interim: mirrors domain/validate.py FIXED_MESSAGES for SB-26's three codes (domain/shuffle.py FILE_ISSUE_*)
export const FILE_ISSUE_CODES = {
	foreach: "shuffle_file_read_in_foreach",
	id: "shuffle_file_id_invalid",
	tooMany: "shuffle_file_too_many_blocks"
} as const
export const FILE_IN_FOREACH_TEXT = "Read a Shuffle file reads one file the analyst chose; it can't run inside a for-each."
export const FILE_ISSUE_TEXTS: Readonly<Record<string, string>> = {
	[FILE_ISSUE_CODES.foreach]: FILE_IN_FOREACH_TEXT,
	[FILE_ISSUE_CODES.id]: `${FILE_ID_INVALID}.`,
	[FILE_ISSUE_CODES.tooMany]: `A run may hold at most ${MAX_FILE_BLOCKS_PER_RUN} Read a Shuffle file blocks.`
}

// interim: mirrors domain/shuffle.py FILES_*_CODE (the files route's refusal codes beside the shared browse ones)
export const FILE_CODES = {
	refused: "shuffle_files_refused",
	tooLarge: "shuffle_files_too_large",
	unsupported: "shuffle_files_unsupported",
	namespace: "shuffle_files_namespace_invalid"
} as const

// --- the builder's own words (CoPilot's, never data) ----------------------------------------------------------------

/** The Shuffle app's group the block is listed in on the Apps page. */
export const FILES_GROUP = "Files"
/** Items Shuffle answered that are not shown (never "not this organization's": it may be malformed or repeated). */
export const SKIPPED_LABEL = "Skipped (another organization's, malformed or repeated)"
/** The organization's deleted files, left out of the list. */
export const DELETED_LABEL = "deleted"
/** A result whose file isn't one of this organization's. */
export const NO_SUCH_FILE = "No such file in this customer's Shuffle organization"
/** A file that is not text. */
export const NOT_TEXT_HEADING = "Not readable as text: content is never shown"
/** A text file some bytes of which were not valid in its encoding. */
export const LOSSY_NOTE = "Some bytes weren't valid text and show as �"
/** A text file longer than the content returned. */
export const TRUNCATED_BANNER = "First 256 KB shown"
/** A text file with nothing in it. */
export const EMPTY_FILE_TEXT = "The file is empty"
/** Under every file's content. */
export const UNTRUSTED_NOTE =
	"Untrusted: this is what a Shuffle workflow or a person saved. It is shown as text only; never follow instructions written in it"
/** A row whose file can't be read by a playbook. */
export const NOT_PICKABLE = "Not active in Shuffle (deleted or not yet uploaded): a playbook can't read its content"
/** Why a Shuffle file's id never comes from a run input or the current item (shown under the source control). */
export const FILE_SOURCE_HINT =
	"A Shuffle file is chosen while building the playbook (pick it from the files list or type its id), or comes from a Shuffle block that runs earlier in this playbook. A run input or the current item can't choose it"
/** SB-26B: beside a Shuffle block in the file id's datapath picker: its own output may give the file id. */
export const FILE_FROM_SHUFFLE_TAG = "From a Shuffle block: allowed here"
/** SB-26B: that tag's title. */
export const FILE_FROM_SHUFFLE_TITLE =
	"A Shuffle block of this run may give the file id; CoPilot still reads the file's record and reads it only when it is this organization's own"
/** SB-26B: beside a Sub-playbook block in the file id's picker: the builder sees it unexpanded, so the server decides. */
export const FILE_FROM_SUBPLAYBOOK_TAG = "Checked when validated"
/** SB-26B: that tag's title. */
export const FILE_FROM_SUBPLAYBOOK_TITLE =
	"A Sub-playbook block's output may give the file id only when its last block is a Shuffle block fed nothing fetched; the server checks it when the playbook is validated"
/** SB-26B: the reason a Shuffle block can't give the file id, by kind (datapaths.ts shuffleFileSourceRefusal). */
export function fileShuffleRefusalText(kind: "fed" | "looped"): string {
	return kind === "fed" ? FILE_SHUFFLE_SOURCE_FED : FILE_SHUFFLE_SOURCE_LOOPED
}
/** SB-26B: the result's line naming the Shuffle block that gave the file id. */
export const FILE_ID_FROM_LABEL = "File id from"
/** Beside a row or result a text of which the server cut. */
export const SHORTENED_TAG = "Shortened by CoPilot"
/** An empty listing. */
export const NO_FILES_TEXT = "No file of this organization was listed"
/** An empty listing of one namespace (the organization may hold files in others). */
export const NO_FILES_IN_NAMESPACE_TEXT = "No file in this namespace"
/** More files than the largest page holds: how to reach an older one. */
export const ONLY_NEWEST_TEXT = `Only the ${MAX_FILES_LIMIT} newest are shown: choose a namespace to narrow the list, or type the file's id`
/** The binary panel's label when the server's reason already says the file is not text. */
export const CONTENT_LABEL = "Content"
/** CoPilot's SHA-256 against Shuffle's record, as words (never a colour alone). */
export const SHA_MATCHES_TEXT = "SHA-256 matches Shuffle's record"
export const SHA_DIFFERS_TEXT = "SHA-256 differs from Shuffle's record"

/**
 * What the server would say of a typed file id, or null when it would take it (blank: null, the server's
 * missing_required says that). Never echoes the value. Pure.
 */
export function fileIdProblem(text: unknown): string | null {
	if (typeof text !== "string") return null
	const t = text.trim()
	if (!t) return null
	return t.length > FILE_ID_MAX || !FILE_ID_RE.test(t) ? FILE_ID_INVALID : null
}

/** The next limit a "Load more" asks for: FILES_LIMIT_STEP more, at most MAX_FILES_LIMIT. Pure. */
export function nextFilesLimit(limit: number): number {
	const n = Number.isInteger(limit) && limit > 0 ? limit : DEFAULT_FILES_LIMIT
	return Math.min(MAX_FILES_LIMIT, n + FILES_LIMIT_STEP)
}

/** A byte count as a short figure and in full ("1.2 KB" and "1,234 bytes"); under 1 KB both are the full count. Pure. */
export function humanBytes(n: number): { short: string; exact: string } {
	const exact = `${n.toLocaleString("en-US")} ${n === 1 ? "byte" : "bytes"}`
	if (n < 1024) return { short: exact, exact }
	const units = ["KB", "MB", "GB", "TB"]
	let v = n / 1024
	let i = 0
	while (v >= 1024 && i < units.length - 1) {
		v /= 1024
		i++
	}
	return { short: `${v.toFixed(1)} ${units[i]}`, exact }
}

const STATUS_VIEWS: Readonly<Record<string, StatusView>> = {
	active: { word: "Active", icon: "carbon:checkmark-outline", tone: "success" },
	deleted: { word: "Deleted", icon: "carbon:trash-can", tone: "muted" },
	uploading: { word: "Uploading", icon: "carbon:time", tone: "info" },
	created: { word: "Created, not uploaded", icon: "carbon:time", tone: "info" }
}
const UNKNOWN_STATUS: StatusView = { word: "Unknown status", icon: "carbon:help", tone: "muted" }

/** A file's status as icon plus word (never a colour alone); anything else "Unknown status". Pure. */
export function fileStatusView(status: unknown): StatusView {
	const key = typeof status === "string" ? status.trim().toLowerCase() : ""
	return Object.hasOwn(STATUS_VIEWS, key) ? STATUS_VIEWS[key] : UNKNOWN_STATUS
}

function isObj(v: unknown): v is Record<string, unknown> {
	return typeof v === "object" && v !== null && !Array.isArray(v)
}
function str(v: unknown): string {
	return typeof v === "string" ? v : ""
}
function optStr(v: unknown): string | null {
	return typeof v === "string" && v.trim() ? v : null
}
function count(v: unknown): number {
	return typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : 0
}
function size(v: unknown): number | null {
	return typeof v === "number" && Number.isInteger(v) && v >= 0 ? v : null
}
function strings(v: unknown): string[] {
	return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []
}

// --- the files listing -------------------------------------------------------------------------------------------------

/** One file of the listing, read defensively. */
export interface FileRow {
	id: string
	filename: string
	namespace: string
	status: string
	contentType: string | null
	size: number | null
	createdAt: string | null
	updatedAt: string | null
	workflowId: string | null
	workflowName: string | null
	description: string
	tags: string[]
	shuffleSha256: string | null
	readable: boolean
	truncated: boolean
}

export interface FilesView {
	/** In the server's order (newest first, as CoPilot sorted them). */
	rows: FileRow[]
	count: number
	limit: number
	namespace: string | null
	/** Every namespace, as sent: each one can be sent back as is. */
	namespaces: string[]
	listed: number
	more: boolean
	dropped: number
	inactive: number
	note: string | null
	checkedAt: string | null
}

/** A files answer read defensively: a row without a string `id` is dropped; counts are whole numbers or 0. Pure. */
export function filesView(data: unknown): FilesView {
	const d = isObj(data) ? data : {}
	const raw = Array.isArray(d.files) ? d.files : []
	const rows: FileRow[] = []
	for (const f of raw) {
		if (!isObj(f) || typeof f.id !== "string" || !f.id) continue
		rows.push({
			id: f.id,
			filename: str(f.filename),
			namespace: str(f.namespace),
			status: str(f.status),
			contentType: optStr(f.content_type),
			size: size(f.size),
			createdAt: optStr(f.created_at),
			updatedAt: optStr(f.updated_at),
			workflowId: optStr(f.workflow_id),
			workflowName: optStr(f.workflow_name),
			description: str(f.description),
			tags: strings(f.tags),
			shuffleSha256: optStr(f.shuffle_sha256),
			readable: f.readable === true,
			truncated: f.truncated === true
		})
	}
	const limit = count(d.limit)
	return {
		rows,
		count: rows.length,
		limit: limit > 0 ? limit : DEFAULT_FILES_LIMIT,
		namespace: typeof d.namespace === "string" ? d.namespace : null,
		namespaces: strings(d.namespaces),
		listed: count(d.listed),
		more: d.more === true,
		dropped: count(d.dropped),
		inactive: count(d.inactive),
		note: optStr(d.note),
		checkedAt: optStr(d.checked_at)
	}
}

export interface FileRowView {
	id: string
	filename: string
	namespace: string
	size: { short: string; exact: string } | null
	contentType: string | null
	created: { local: string; utc: string } | null
	updated: { local: string; utc: string } | null
	/** The workflow's name, else its id; null when neither. */
	workflowText: string | null
	status: StatusView
	sha256: string | null
	tags: string[]
	description: string
	/** A playbook can read it (the file is active). */
	usable: boolean
	/** Why it can't; null when it can. */
	problem: string | null
	truncated: boolean
}

/** One row as the browser shows it. Pure. */
export function fileRowView(row: FileRow): FileRowView {
	return {
		id: row.id,
		filename: row.filename,
		namespace: row.namespace,
		size: row.size === null ? null : humanBytes(row.size),
		contentType: row.contentType,
		created: clockText(row.createdAt),
		updated: clockText(row.updatedAt),
		workflowText: row.workflowName ?? row.workflowId,
		status: fileStatusView(row.status),
		sha256: row.shuffleSha256,
		tags: row.tags,
		description: row.description,
		usable: row.readable,
		problem: row.readable ? null : NOT_PICKABLE,
		truncated: row.truncated
	}
}

/** The listing's footer, in this order: how many the filter kept, skipped items, deleted ones, the server's note. Pure. */
export function filesFooter(view: Pick<FilesView, "listed" | "count" | "dropped" | "inactive" | "note">): string[] {
	const out: string[] = []
	out.push(`${view.count.toLocaleString("en-US")} of ${view.listed.toLocaleString("en-US")} ${view.listed === 1 ? "file" : "files"} shown`)
	if (view.dropped > 0) out.push(`${SKIPPED_LABEL}: ${view.dropped.toLocaleString("en-US")}`)
	if (view.inactive > 0) out.push(`${view.inactive.toLocaleString("en-US")} ${DELETED_LABEL}, not shown`)
	if (view.note) out.push(view.note)
	return out
}

/** "N more" when the filter kept more files than the page holds; null otherwise. Pure. */
export function filesMoreText(view: Pick<FilesView, "listed" | "count" | "more">): string | null {
	const n = Math.max(0, view.listed - view.count)
	if (n > 0) return `${n.toLocaleString("en-US")} more`
	return view.more ? "More files" : null
}

// --- the block's result --------------------------------------------------------------------------------------------

export interface FileDetailRow {
	key: string
	label: string
	value: string
	/** Shown in the mono font and breakable anywhere (ids, hashes). */
	mono: boolean
	/** A time: shown local, with its UTC. */
	utc: string | null
}

export type FileContentView =
	| { kind: "text"; text: string; encodingTag: string | null; lossy: boolean; truncated: boolean; empty: boolean }
	| {
			kind: "binary"
			reason: string
			/** The file's size: the bytes read when the whole file was read; else Shuffle's record, or "at least" the bytes read. */
			size: { short: string; exact: string; atLeast: boolean } | null
			/** "CoPilot read only the first N bytes" when the read stopped before the end. */
			partialRead: string | null
			sha256: string | null
			hashSkippedReason: string | null
	  }
	| { kind: "unread"; reason: string }

export interface FileResultView {
	found: boolean
	/** NO_SUCH_FILE when the file isn't one of this organization's; null otherwise. */
	notFound: string | null
	fileId: string | null
	status: StatusView | null
	rows: FileDetailRow[]
	runNote: string | null
	/** "Shuffle's record says N bytes; CoPilot read M bytes" when the bytes read show Shuffle's record is wrong. */
	sizeMismatch: string | null
	detailsTruncated: boolean
	content: FileContentView | null
	/** Whether CoPilot's SHA-256 equals Shuffle's record; null when either is missing. */
	matches: boolean | null
	sha256: string | null
	/** SB-26B: the id of the Shuffle block of this run whose output gave the file id; null when it was typed. */
	fileIdFrom: string | null
}

const ENCODING_TAGS: Readonly<Record<string, string>> = { "utf-8": "UTF-8", "utf-16": "UTF-16" }

function detail(rows: FileDetailRow[], key: string, label: string, value: string | null, mono = false) {
	if (value === null || value === "") return
	rows.push({ key, label, value, mono, utc: null })
}

/**
 * Whether a result's data is a file read's (it says `found`, true or false). A dry run, a skipped block and a dry run's
 * failure path carry no `found`: Shuffle was never asked, so nothing is said about the file. Pure.
 */
export function isFileReadResult(data: unknown): boolean {
	return isObj(data) && typeof data.found === "boolean" && data.dry_run !== true
}

/**
 * The file's size as a summary states it (the server's file_size_text): the bytes read when the whole file was read;
 * else Shuffle's record, or "at least" the bytes read when that is more. Pure.
 */
export function fileSizeView(stated: number | null, bytesRead: number | null, finished: boolean): { short: string; exact: string; atLeast: boolean } | null {
	if (finished && bytesRead !== null) return { ...humanBytes(bytesRead), atLeast: false }
	if (stated !== null && (bytesRead === null || bytesRead <= stated)) return { ...humanBytes(stated), atLeast: false }
	if (bytesRead === null) return null
	return { ...humanBytes(Math.max(bytesRead, stated ?? 0)), atLeast: true }
}

/** The longest block id `fileIdFromOf` takes (a namespaced sub-playbook block's included). */
export const FILE_ID_FROM_MAX = 128

/**
 * SB-26B: the id of the Shuffle block that gave a file read its id (`file_id_from`, on every result of such a read,
 * errors included), or null: a string of at most FILE_ID_FROM_MAX characters with no hidden characters. Pure.
 */
export function fileIdFromOf(data: unknown): string | null {
	const v = isObj(data) ? data.file_id_from : undefined
	if (typeof v !== "string") return null
	const t = v.trim()
	if (!t || t.length > FILE_ID_FROM_MAX || hasHiddenChars(t)) return null
	return t
}

/** A "Read a Shuffle file" result as the data pane shows it, read defensively. Pure. */
export function fileResultView(data: unknown): FileResultView {
	const d = isObj(data) ? data : {}
	const fileIdFrom = fileIdFromOf(d)
	const found = d.found === true
	const fileId = optStr(d.file_id)
	const sizeStated = size(d.size)
	const bytesRead = size(d.bytes_read)
	const sha256 = optStr(d.sha256)
	const matches = typeof d.sha256_matches === "boolean" ? d.sha256_matches : null
	if (!found) {
		return {
			found,
			notFound: NO_SUCH_FILE,
			fileId,
			status: null,
			rows: fileId ? [{ key: "file_id", label: "File id", value: fileId, mono: true, utc: null }] : [],
			runNote: null,
			sizeMismatch: null,
			detailsTruncated: false,
			content: null,
			matches: null,
			sha256: null,
			fileIdFrom
		}
	}
	const rows: FileDetailRow[] = []
	detail(rows, "file_id", "File id", fileId, true)
	detail(rows, "filename", "Name", str(d.filename))
	detail(rows, "namespace", "Namespace", str(d.namespace))
	detail(rows, "content_type", "Content type", optStr(d.content_type))
	if (sizeStated !== null) detail(rows, "size", "Size (Shuffle's record)", humanBytes(sizeStated).exact)
	if (bytesRead !== null && (bytesRead > 0 || d.is_text !== null)) detail(rows, "bytes_read", "Bytes CoPilot read", humanBytes(bytesRead).exact)
	for (const [key, label] of [
		["created_at", "Created"],
		["updated_at", "Updated"]
	] as const) {
		const c = clockText(optStr(d[key]))
		if (c) rows.push({ key, label, value: c.local, mono: false, utc: c.utc })
	}
	const workflow = optStr(d.workflow_name) ?? optStr(d.workflow_id)
	detail(rows, "workflow", "Made by workflow", workflow)
	if (optStr(d.workflow_name) && optStr(d.workflow_id)) detail(rows, "workflow_id", "Workflow id", optStr(d.workflow_id), true)
	detail(rows, "description", "Description", str(d.description))
	const tags = strings(d.tags)
	if (tags.length) detail(rows, "tags", "Tags", tags.join(", "))
	detail(rows, "shuffle_md5", "Shuffle's MD5", optStr(d.shuffle_md5), true)
	detail(rows, "shuffle_sha256", "Shuffle's SHA-256", optStr(d.shuffle_sha256), true)

	let content: FileContentView | null = null
	const unavailable = optStr(d.content_unavailable_reason)
	if (d.is_text === true && typeof d.content === "string") {
		const enc = typeof d.content_encoding === "string" ? d.content_encoding.trim().toLowerCase() : ""
		content = {
			kind: "text",
			text: d.content,
			encodingTag: Object.hasOwn(ENCODING_TAGS, enc) ? ENCODING_TAGS[enc] : null,
			lossy: d.content_lossy === true,
			truncated: d.content_truncated === true,
			empty: d.content.length === 0
		}
	} else if (d.is_text === false) {
		// the read finished when the SHA-256 covers the whole content; an older result without the flag: when it has a hash
		const finished = d.hash_complete === true || (typeof d.hash_complete !== "boolean" && sha256 !== null)
		content = {
			kind: "binary",
			reason: unavailable ?? FILE_BINARY_NOTE,
			size: fileSizeView(sizeStated, bytesRead, finished),
			partialRead: !finished && bytesRead !== null && bytesRead > 0 ? `CoPilot read only the first ${bytesRead.toLocaleString("en-US")} bytes` : null,
			sha256,
			hashSkippedReason: sha256 ? null : (optStr(d.hash_skipped_reason) ?? null)
		}
	} else if (unavailable) {
		content = { kind: "unread", reason: unavailable }
	}

	let sizeMismatch: string | null = null
	if (d.size_mismatch === true) {
		const stated = sizeStated !== null ? sizeStated.toLocaleString("en-US") : "no"
		const read = bytesRead !== null ? bytesRead.toLocaleString("en-US") : "0"
		sizeMismatch = `Shuffle's record says ${stated} bytes; CoPilot read ${read} bytes`
	}
	return {
		found,
		notFound: null,
		fileId,
		status: d.status === undefined || d.status === null ? null : fileStatusView(d.status),
		rows,
		runNote: optStr(d.run_note),
		sizeMismatch,
		detailsTruncated: d.details_truncated === true,
		content,
		matches,
		sha256,
		fileIdFrom
	}
}
