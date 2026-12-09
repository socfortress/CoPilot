// SB-5: the Shuffle datastore blocks in the builder (Read, Write, Delete one key of the customer's Shuffle
// organization's datastore), as pure functions: no Vue, no I/O. The rules the backend applies to a typed key,
// category and value (domain/shuffle.py datastore_key / datastore_category / datastore_value), mirrored so the
// inspector can say what is wrong while the analyst types; the server's checks stay the only ones that count (its
// fixed issues ring the block at Validate and launch). The secret check here is a deliberate subset, worded "may".
//
// Every value is shown through mustache or visibleText by the caller, never as markup.
import { isShuffleDatastoreType, SHUFFLE_DATASTORE_TYPE } from "./shuffle"
import { hasHiddenChars, HIDDEN_CHARS_WARNING } from "./untrustedText"

// interim: mirrors domain/shuffle.py MAX_DATASTORE_VALUE_BYTES (64 * 1024)
export const MAX_DATASTORE_VALUE_BYTES = 65536
// interim: mirrors domain/shuffle.py DATASTORE_LIST_TOP
export const DATASTORE_LIST_TOP = 50
// interim: mirrors domain/shuffle.py DATASTORE_ITEM_VALUE_MAX (UTF-8 bytes of each listed value)
export const DATASTORE_ITEM_VALUE_MAX = 2000
// interim: mirrors domain/shuffle.py MAX_DATASTORE_BLOCKS_PER_RUN
export const MAX_DATASTORE_BLOCKS_PER_RUN = 20
// interim: mirrors domain/shuffle.py DATASTORE_DEFAULT_CATEGORY. RB-25: the fallback only: the browser uses the
// server's `default_category` (the categories answer) whenever it said one; categoryCheck still mirrors the backend's rule.
export const DATASTORE_DEFAULT_CATEGORY = "copilot"
// interim: mirrors domain/shuffle.py DATASTORE_MODE_LIST (the read block's "every key of the category" mode)
export const DATASTORE_MODE_LIST = "list"
/** The group the three blocks are listed under in the Shuffle app of Apps & Actions. */
export const DATASTORE_GROUP = "Datastore"

// interim: mirrors domain/shuffle.py DATASTORE_KEY, DATASTORE_WRITE_KEY, DATASTORE_READ_CATEGORY, DATASTORE_WRITE_CATEGORY
// (each a whole match: Python's fullmatch) and _TEMPLATE_SYNTAX (a search). The drift spec compiles the backend's own
// sources and checks every one matches exactly what these do. `\w` is ASCII here (no `u` flag): [A-Za-z0-9_].
export const DATASTORE_KEY_RE = /^[\w.:@-]{1,128}$/
export const DATASTORE_WRITE_KEY_RE = /^[a-z0-9.:@-]{1,128}$/i
export const DATASTORE_READ_CATEGORY_RE = /^[\w.:-]{1,128}$/
export const DATASTORE_WRITE_CATEGORY_RE = /^copilot(?:_[a-z0-9_.-]{1,64})?$/
export const DATASTORE_TEMPLATE_RE = /\{\{|\}\}|\{%|%\}|\$[a-z_{]/i

// interim: mirrors domain/shuffle.py DATASTORE_RESTRICTED_CATEGORIES and DATASTORE_RESTRICTED_PREFIXES
export const DATASTORE_RESTRICTED_CATEGORIES: readonly string[] = ["protected", "vulns", "vulnerabilities"]
export const DATASTORE_RESTRICTED_PREFIXES: readonly string[] = ["shuffle-", "shuffle_"]

// interim: the backend's fixed texts (domain/shuffle.py), word for word; the drift spec checks each one
export const DATASTORE_UNTRUSTED_ID =
	"A datastore key or category must be typed or an alert entity: fetched data can't choose which entry is read, written or deleted"
export const DATASTORE_NEEDS_KEY = "Name the datastore key to read, or choose to list the category's keys"
export const DATASTORE_KEY_INVALID =
	"A datastore key is 1 to 128 letters, digits or . _ : @ -, holds nothing secret-looking and doesn't end with _ followed by its category"
export const DATASTORE_WRITE_KEY_INVALID =
	"A datastore key CoPilot writes or deletes can't hold _ (Shuffle could file it under another key's name); use . : @ or - instead"
export const DATASTORE_CATEGORY_INVALID = "A datastore category is 1 to 128 letters, digits or . _ : -"
export const DATASTORE_CATEGORY_REFUSED =
	"CoPilot writes and deletes only in the copilot category or one starting with copilot_, never in a Shuffle workflow's own"
export const DATASTORE_CATEGORY_SHAPE = "A copilot_ category is copilot_ followed by 1 to 64 letters, digits or . _ -"
export const DATASTORE_CATEGORY_RESTRICTED = "CoPilot doesn't read Shuffle's protected category or its own internal categories"
export const DATASTORE_VALUE_EMPTY = "The value to store in the Shuffle datastore is empty"
export const DATASTORE_VALUE_TOO_LARGE = "The value to store in the Shuffle datastore is larger than 64 KB"
export const DATASTORE_VALUE_CONTROL = "The value to store in the Shuffle datastore holds control or hidden characters"
export const DATASTORE_VALUE_TEMPLATE = "The value to store holds Shuffle template syntax, which CoPilot does not pass on"
export const DATASTORE_VALUE_SECRET = "The value to store looks like it holds a secret, so CoPilot won't store it in Shuffle"

// --- SB-10: values stored under a secret-named key or category -------------------------------------------------------
// interim: the backend's fixed texts (domain/shuffle.py), word for word; the drift spec checks each one
/** Why the server hid a value (`value_redacted_reason`): its key or category is named like a secret. */
export const DATASTORE_VALUE_HIDDEN =
	"Value hidden: the key or category it is stored under is named like a secret (a password, token or API key), so CoPilot doesn't show it"
/** Why the server refuses a write under a key or category named like a secret. */
export const DATASTORE_SECRET_NAME =
	"CoPilot doesn't store a value under a datastore key or category named like a secret (a password, token or API key); keep credentials in Shuffle's saved credentials"

// interim: mirrors domain/shuffle.py SECRET_NAME (its leading (?i) as the i flag), _NAME_SEPARATORS and _TOKEN_SCAN_MAX
// (datastore_secret_named); the drift spec compiles the backend's own sources and checks every one decides the same.
// eslint-disable-next-line regexp/no-dupe-disjunctions -- the backend's pattern verbatim (its apikey alternative included)
export const DATASTORE_SECRET_NAME_RE = /(password|passwd|passphrase|secret|token|api[_-]?key|apikey|private[_-]?key|credential)/i
/** Every run of characters other than letters and digits (only ever used in `.replace`, so the g flag keeps no state). */
// eslint-disable-next-line regexp/use-ignore-case -- the backend's class verbatim, so the drift spec can compare sources
export const DATASTORE_NAME_SEPARATORS_RE = /[^A-Za-z0-9]+/g
export const SECRET_NAME_SCAN_MAX = 256

/** The first `max` code points of a text (Python's `text[:max]`, which counts code points, not UTF-16 units). */
function headCodePoints(text: string, max: number): string {
	let out = ""
	let n = 0
	for (const ch of text) {
		if (n >= max) break
		out += ch
		n++
	}
	return out
}

/**
 * Whether a datastore key or category is named like a secret, as the server decides it (domain/shuffle.py
 * datastore_secret_named): its first 256 characters, every run of characters other than letters and digits read as
 * `_`, then the secret-name pattern. Advisory: applied to a write's typed key or category only (never a read or a
 * delete), and the server's check is the one that counts. Pure.
 */
export function datastoreSecretNamed(name: unknown): boolean {
	if (typeof name !== "string") return false
	return DATASTORE_SECRET_NAME_RE.test(headCodePoints(name, SECRET_NAME_SCAN_MAX).replace(DATASTORE_NAME_SEPARATORS_RE, "_"))
}

/** The tag a hidden value shows in its place. */
export const VALUE_HIDDEN_TAG = "Value hidden"
/** A hidden value whose size the server didn't send (the backend's drift text says the same). */
export const HIDDEN_SIZE_NOT_RECORDED = "size not recorded"
// interim: mirrors domain/shuffle.py REDACTED (what project_datastore_entry puts in place of a hidden value)
export const DATASTORE_REDACTED = "[REDACTED]"

/** A datastore value the server hid: its reason and size, never the value (it never reaches the browser). */
export interface HiddenDatastoreValue {
	reason: string
	bytes: number | null
	/** "1,234 bytes", or HIDDEN_SIZE_NOT_RECORDED. */
	sizeText: string
}

/**
 * SB-10: whether a datastore entry (a read's result, one of a listed category's items, a for-each row's result) carries
 * a value the server hid because its key or category is named like a secret (domain/shuffle.py
 * project_datastore_entry: `value` is its marker, with `value_redacted`, `value_redacted_reason`, `value_bytes`).
 * Needs the server's own flag (exactly `true`) and its marker in `value`, so a record carrying a real value is never
 * shown as hidden; never judges the key itself. The reason is always the server's fixed text (DATASTORE_VALUE_HIDDEN,
 * pinned by a drift test), never the record's own, so a record can't word the tag. The caller decides where an entry
 * can sit (isDatastoreEntryPath, on a datastore block's result only). null for any other entry. Pure.
 */
export function hiddenDatastoreValue(entry: unknown): HiddenDatastoreValue | null {
	if (typeof entry !== "object" || entry === null || Array.isArray(entry)) return null
	const rec: Record<string, unknown> = { ...entry }
	if (rec.value_redacted !== true || rec.value !== DATASTORE_REDACTED) return null
	const raw = rec.value_bytes
	const bytes = typeof raw === "number" && Number.isInteger(raw) && raw >= 0 ? raw : null
	return { reason: DATASTORE_VALUE_HIDDEN, bytes, sizeText: bytes !== null ? `${bytes.toLocaleString()} bytes` : HIDDEN_SIZE_NOT_RECORDED }
}

function isListIndex(p: string | number | undefined): boolean {
	return typeof p === "number" && Number.isInteger(p) && p >= 0
}

/**
 * Where a datastore block's output holds an entry the server projected (project_datastore_entry): the result itself (a
 * single read), `items.N` (a listed category), and the same under a for-each row (`runs.N.result`,
 * `runs.N.result.items.M`). Nowhere else: a value parsed into `value_json`, or any deeper record, is data, never the
 * server's projection. Pure.
 */
export function isDatastoreEntryPath(parts: readonly (string | number)[]): boolean {
	let rest = parts
	if (rest.length >= 3 && rest[0] === "runs" && isListIndex(rest[1]) && rest[2] === "result") rest = rest.slice(3)
	if (rest.length === 0) return true
	return rest.length === 2 && rest[0] === "items" && isListIndex(rest[1])
}

/**
 * The reason as it reads beside the tag: the server's text starts "Value hidden: ", which the tag already says, so that
 * one known prefix goes (the next letter capitalised); any other text is shown whole. Pure.
 */
export function hiddenReasonText(reason: string): string {
	const prefix = `${VALUE_HIDDEN_TAG}: `
	if (!reason.startsWith(prefix) || reason.length === prefix.length) return reason
	const rest = reason.slice(prefix.length)
	return rest.charAt(0).toUpperCase() + rest.slice(1)
}

/** The server's validation codes for the datastore blocks (domain/shuffle.py DATASTORE_ISSUE_*): shown as its text. */
export const DATASTORE_ISSUE_CODES: readonly string[] = [
	"shuffle_datastore_needs_key",
	"shuffle_datastore_key_invalid",
	"shuffle_datastore_key_underscore",
	"shuffle_datastore_category_shape",
	"shuffle_datastore_category_restricted",
	"shuffle_datastore_category_invalid",
	"shuffle_datastore_category_refused",
	"shuffle_datastore_value_invalid",
	"shuffle_datastore_too_many_blocks",
	// SB-10: never a write under a secret-named key or category (the inspector warns as the key or category is typed)
	"shuffle_datastore_secret_name",
	// SB-9: a datastore read or write in a for-each
	"shuffle_datastore_list_in_foreach",
	"shuffle_datastore_foreach_too_many_items",
	"shuffle_datastore_foreach_items_capped",
	"shuffle_datastore_foreach_item_unused"
]

// --- SB-9: a datastore read or write in a bounded for-each ---------------------------------------------------------
// interim: mirrors domain/shuffle.py MAX_DATASTORE_FOREACH_ITEMS (the run's 25 writes: one write loop may spend them all)
export const MAX_DATASTORE_FOREACH_ITEMS = 25
// interim: the backend's fixed texts (domain/shuffle.py), word for word; the drift spec checks each one
/** The `item_cap.note` of a datastore loop whose list was cut. */
export const DATASTORE_FOREACH_ITEMS_CUT = `a Shuffle datastore block runs over at most ${MAX_DATASTORE_FOREACH_ITEMS} items`
/** The run's backstop when a read listing its category reaches a for-each. */
export const DATASTORE_LIST_NOT_IN_FOREACH =
	"Listing a Shuffle datastore category reads the same keys for every item, so it can't run once per item; nothing was sent"
/** The run's backstop when no entry input of a looping datastore block reads the item. */
export const DATASTORE_SAME_EVERY_ITEM =
	"This Shuffle datastore block would read or write the same entry for every item, so it can't run once per item; nothing was sent"
// interim: mirrors domain/shuffle.py DATASTORE_ITEM_INPUTS (at least one of them must read the current item)
export const DATASTORE_ITEM_INPUTS: Readonly<Record<string, readonly string[]>> = {
	shuffle_datastore_read: ["key", "category"],
	shuffle_datastore_write: ["key", "category", "value"]
}
// interim: domain/validate.py FIXED_MESSAGES for SB-9's codes, word for word (the drift spec checks each one)
export const DATASTORE_LIST_IN_FOREACH_TEXT =
	"Listing a Shuffle datastore category reads the same keys every time, so it can't run inside a for-each; read one key per item instead."
export const DATASTORE_FOREACH_TOO_MANY_TEXT = `A Shuffle datastore block runs over at most ${MAX_DATASTORE_FOREACH_ITEMS} items, and this for-each list is longer.`
export const DATASTORE_FOREACH_CAPPED_TEXT = `This Shuffle datastore block runs over the first ${MAX_DATASTORE_FOREACH_ITEMS} items of its list at most; a longer list is cut and the block says so.`
export const DATASTORE_FOREACH_ITEM_UNUSED_TEXT =
	"This Shuffle datastore block would read or write the same entry for every item of its for-each; bind its key (or its category or value) to the item."
/** SB-9's validation codes with their fixed messages. */
export const DATASTORE_FOREACH_ISSUE_TEXTS: Readonly<Record<string, string>> = {
	shuffle_datastore_list_in_foreach: DATASTORE_LIST_IN_FOREACH_TEXT,
	shuffle_datastore_foreach_too_many_items: DATASTORE_FOREACH_TOO_MANY_TEXT,
	shuffle_datastore_foreach_items_capped: DATASTORE_FOREACH_CAPPED_TEXT,
	shuffle_datastore_foreach_item_unused: DATASTORE_FOREACH_ITEM_UNUSED_TEXT
}
// interim: mirrors services/executor.py _WRITE_CAP_NOT_SENT (a write loop's row the run's write budget left unsent)
export const DATASTORE_WRITE_CAP_NOT_SENT = "Not sent: a run may make at most 25 writes (to its alert, its cases and Shuffle)"
// interim: mirrors the dry run's note on a datastore write loop (services/executor.py)
export const DATASTORE_DRY_RUN_WRITE_NOTE = "; each item is one of the run's 25 writes"

/** The builder's own note on a datastore Read that may loop (the Advanced tab and the datapath picker). */
export const DATASTORE_FOREACH_READ_NOTE =
	"At most 25 items; each item is one datastore read, and the loop stops when Shuffle refuses (a rate limit, a shared or unreachable Shuffle, CoPilot's Shuffle credentials rejected); a key Shuffle refuses fails only its item"
/** The builder's own note on a datastore Write that may loop. */
export const DATASTORE_FOREACH_WRITE_NOTE =
	"At most 25 items; each item is one datastore write, one of the run's 25 writes, and the loop stops when Shuffle refuses (a rate limit, a shared or unreachable Shuffle, CoPilot's Shuffle credentials rejected); a key Shuffle refuses fails only its item"

/**
 * Whether a datastore block in a for-each binds one of the inputs that choose its entry (DATASTORE_ITEM_INPUTS) to the
 * current item (validate.py datastore_reads_item); true for any other type. Pure.
 */
export function datastoreReadsItem(nodeType: unknown, bindings: Readonly<Record<string, unknown>> | null | undefined): boolean {
	const names = typeof nodeType === "string" && Object.hasOwn(DATASTORE_ITEM_INPUTS, nodeType) ? DATASTORE_ITEM_INPUTS[nodeType] : undefined
	if (!names) return true
	const b = bindings ?? {}
	return names.some(name => {
		const v = Object.hasOwn(b, name) ? b[name] : undefined
		return typeof v === "object" && v !== null && !Array.isArray(v) && "item" in v
	})
}

/**
 * What the builder says to do when a looping datastore block reads no item (the server's text names a category too,
 * but the builder never binds a category to the item, and a read has no value). Null for any other type. Pure.
 */
export function datastoreItemRemedy(nodeType: unknown): string | null {
	if (nodeType === SHUFFLE_DATASTORE_TYPE.read)
		return "To fix it, bind the key to the current item: open the key's datapath picker on the Inputs tab and choose Current item."
	if (nodeType === SHUFFLE_DATASTORE_TYPE.write)
		return "To fix it, bind the key or the value to the current item: open its datapath picker on the Inputs tab and choose Current item."
	return null
}

/** Why the Read select's "Every key of the category" is closed while the read loops (shown beside the option). */
export const DATASTORE_MODE_LIST_CLOSED_SUFFIX = " (not in a for-each)"

/** Whether the mode select's option is closed: a read looping over a list never lists its category. */
export function datastoreModeOptionDisabled(nodeType: unknown, inputName: unknown, foreach: unknown, value: unknown): boolean {
	return nodeType === SHUFFLE_DATASTORE_TYPE.read && inputName === "mode" && !!foreach && value === DATASTORE_MODE_LIST
}

// interim: mirrors domain/taint.py DATASTORE_ID_INPUTS (the inputs that pick which entry a block reads, writes or
// deletes: never fetched data, whatever the block's risk). Kept apart from actionDoc.ts REFUSES_UNTRUSTED_INPUTS.
export const REFUSES_UNTRUSTED_DATASTORE: Readonly<Record<string, readonly string[]>> = {
	shuffle_datastore_read: ["key", "category"],
	shuffle_datastore_write: ["key", "category"],
	shuffle_datastore_delete: ["key", "category"]
}

/** Whether the engine refuses this datastore block's input bound to fetched data (its key or category). */
export function isDatastoreIdInput(nodeType: unknown, inputName: unknown): boolean {
	if (typeof nodeType !== "string" || typeof inputName !== "string") return false
	const list = Object.hasOwn(REFUSES_UNTRUSTED_DATASTORE, nodeType) ? REFUSES_UNTRUSTED_DATASTORE[nodeType] : undefined
	return !!list && list.includes(inputName)
}

/** Why the inspector offers neither a block's output nor the current item for such an input (shown under its source control). */
export const LITERAL_OR_ENTITY_HINT = "Only a typed value or an alert entity: a datastore category never takes a block's output or the current item"

/** The datastore inputs that take a typed value or an alert entity, never another block's output (the category). */
export function literalOrEntityOnly(nodeType: unknown, inputName: unknown): boolean {
	return isShuffleDatastoreType(nodeType) && inputName === "category"
}

function isListMode(bindings: Readonly<Record<string, unknown>>): boolean {
	const mode = Object.hasOwn(bindings, "mode") ? bindings.mode : undefined
	return typeof mode === "string" && mode.trim() === DATASTORE_MODE_LIST
}

/** Whether a datastore read's bindings set it to list its category (domain/shuffle.py datastore_list_mode). */
export function datastoreListMode(bindings: Readonly<Record<string, unknown>> | null | undefined): boolean {
	return isListMode(bindings ?? {})
}

// --- the notes the inspector shows ---------------------------------------------------------------------
// Each input's rule is the server's own help (nodes.py, shown by BindingField): these say only what it doesn't.

/** Under the read's Read select in list mode. */
export const LIST_MODE_NOTE = `Lists up to ${DATASTORE_LIST_TOP} keys of the category. A typed key isn't used; a key bound to another value stays shown, since the engine still refuses fetched data there.`
/** Under a read's key still bound to a value while it lists its category (the engine checks it whatever the mode). */
export const LIST_MODE_KEY_NOTE =
	"Not used to list the category, but still checked: fetched data here is refused. Clear the key if this read doesn't need it."
export const BOUND_NOTE = "Checked when the block runs"
/** What the byte counter's live region announces when a typed value goes over the limit. */
export const OVER_LIMIT_TEXT = "The value is over 64 KB"

/** Whether a read listing its category still binds its key to a value (an entity, a block's output or the current item). */
export function listModeKeyBound(bindings: Readonly<Record<string, unknown>> | null | undefined): boolean {
	const b = bindings ?? {}
	if (!isListMode(b)) return false
	const key = Object.hasOwn(b, "key") ? b.key : undefined
	return key !== undefined && key !== null && typeof key !== "string"
}

// --- the rules ----------------------------------------------------------------------------------------

/** A category as Shuffle stores it: trimmed, lower-cased, spaces as `_`; `default` is no category (""). */
export function normCategory(value: unknown): string {
	const text = typeof value === "string" ? value.trim().toLowerCase().replace(/ /g, "_") : ""
	return text === "default" ? "" : text
}

function blank(v: unknown): boolean {
	return v === null || v === undefined || (typeof v === "string" && !v.trim())
}

function restricted(category: string): boolean {
	const norm = normCategory(category)
	return DATASTORE_RESTRICTED_CATEGORIES.includes(norm) || DATASTORE_RESTRICTED_PREFIXES.some(p => norm.startsWith(p))
}

/**
 * The category a typed value names (lower-cased; empty is copilot), or the backend's problem with it, checked in the
 * backend's order: well-formed, then not restricted (read and write alike), then for a write or delete copilot /
 * copilot_<name> only (a malformed copilot_ name is the shape problem, anything else refused), then (`store`: a write,
 * never a read or a delete; SB-10) not named like a secret.
 */
export function categoryCheck(text: unknown, write: boolean, store = false): { category: string | null; problem: string | null } {
	if (blank(text)) return { category: DATASTORE_DEFAULT_CATEGORY, problem: null }
	if (typeof text !== "string") return { category: null, problem: DATASTORE_CATEGORY_INVALID }
	const lower = text.trim().toLowerCase()
	if (!DATASTORE_READ_CATEGORY_RE.test(lower)) return { category: null, problem: DATASTORE_CATEGORY_INVALID }
	if (restricted(lower)) return { category: null, problem: DATASTORE_CATEGORY_RESTRICTED }
	if (write && !DATASTORE_WRITE_CATEGORY_RE.test(lower)) {
		return { category: null, problem: lower.startsWith("copilot_") ? DATASTORE_CATEGORY_SHAPE : DATASTORE_CATEGORY_REFUSED }
	}
	if (store && datastoreSecretNamed(normCategory(lower))) return { category: null, problem: DATASTORE_SECRET_NAME }
	return { category: lower, problem: null }
}

/** The backend's problem with a typed category, or null when it is fine (an empty one is copilot). */
export function categoryProblem(text: unknown, write: boolean, store = false): string | null {
	return categoryCheck(text, write, store).problem
}

/**
 * An advisory subset of the backend's secret scrubbing (redact_secrets): credentials in a URL, a JWT, an AWS, GitHub,
 * Slack, Google, Stripe or WAF key, a bearer token, and `password=` / `token:` style pairs. The server decides.
 */
const SECRET_PATTERNS: readonly RegExp[] = [
	// credentials in a URL, matched from its "://" (a scheme pattern before it would backtrack over a long value)
	/:\/\/[^\s/:@]+:[^\s/@]+@/,
	// a JWT (its header segment bounded, so a long run of word characters never backtracks over the whole value)
	/eyJ[\w-]{4,1024}\.eyJ[\w-]{4}/,
	/\b(?:AKIA|ASIA)[0-9A-Z]{16}\b/,
	/\bgh[pousr]_[A-Za-z0-9]{20,}/,
	/\bgithub_pat_\w{20,}/,
	/\bxox[abposr]-[A-Za-z0-9-]{10,}/,
	/\bAIza[\w-]{30,}/,
	/\b(?:sk|rk)_live_[0-9A-Za-z]{10,}/,
	/\bwafst_[\w-]{8,}/,
	/\bbearer\s+[\w.~+/=-]{16,}/i,
	/\b(?:password|passwd|secret|token|api[_-]?key)\s*[:=]/i
]

/** Whether a text looks like it holds a secret (advisory: the server's check is the one that counts). */
export function secretLike(text: unknown): boolean {
	return typeof text === "string" && SECRET_PATTERNS.some(re => re.test(text))
}

/**
 * The backend's problem with a typed key, or null when it is fine, in the backend's order: its shape (and nothing
 * secret-looking), then a key ending with `_<category>` or equal to the category (Shuffle's lookup would then read
 * another key's entry), then (`store`: a write, never a read or a delete; SB-10) a key named like a secret, then for a
 * write or delete no `_`. `categoryText` is the typed category (undefined or blank: copilot; null: not known, e.g.
 * bound to an entity, so the suffix check is skipped).
 */
export function keyProblem(text: unknown, categoryText: unknown, write: boolean, store = false): string | null {
	if (typeof text !== "string") return DATASTORE_KEY_INVALID
	const key = text.trim()
	if (!DATASTORE_KEY_RE.test(key) || secretLike(key)) return DATASTORE_KEY_INVALID
	const category = categoryText === null ? null : categoryCheck(categoryText, write, store).category
	const norm = category === null ? "" : normCategory(category)
	if (norm && `_${key.toLowerCase()}`.endsWith(`_${norm}`)) return DATASTORE_KEY_INVALID
	if (store && datastoreSecretNamed(key)) return DATASTORE_SECRET_NAME
	if (write && !DATASTORE_WRITE_KEY_RE.test(key)) return DATASTORE_WRITE_KEY_INVALID
	return null
}

/** What a typed value is: its UTF-8 size against the limit, and what the backend would refuse in it. */
export interface DatastoreValueStats {
	bytes: number
	limit: number
	over: boolean
	empty: boolean
	/** A control (but tab and newline), format or surrogate character: the backend refuses it. */
	control: boolean
	/** A character the inspector marks as hidden that the backend accepts (a line separator, a blank braille). */
	hidden: boolean
	template: boolean
	secretLike: boolean
}

// Cc but tab and newline, Cf and lone surrogates: domain/shuffle.py _unsafe_value_char
const UNSAFE_CHAR = /[\p{Cc}\p{Cf}\p{Cs}]/u

function unsafeChar(text: string): boolean {
	for (const ch of text) {
		if (ch === "\t" || ch === "\n") continue
		if (UNSAFE_CHAR.test(ch)) return true
	}
	return false
}

export function valueStats(text: string): DatastoreValueStats {
	const bytes = new TextEncoder().encode(text).length
	const control = unsafeChar(text)
	return {
		bytes,
		limit: MAX_DATASTORE_VALUE_BYTES,
		over: bytes > MAX_DATASTORE_VALUE_BYTES,
		empty: !text.trim(),
		control,
		hidden: !control && hasHiddenChars(text),
		template: DATASTORE_TEMPLATE_RE.test(text),
		secretLike: secretLike(text)
	}
}

/** "1,234 of 65,536 bytes (64 KB, UTF-8)". */
export function valueCounterText(stats: Pick<DatastoreValueStats, "bytes" | "limit">): string {
	return `${stats.bytes.toLocaleString()} of ${stats.limit.toLocaleString()} bytes (64 KB, UTF-8)`
}

/** What the inspector shows under one input of a datastore block. */
export interface DatastoreFieldNotes {
	help: string[]
	warnings: string[]
	counter: { bytes: number; max: number; over: boolean; text: string } | null
	boundNote: string | null
}

const NONE: DatastoreFieldNotes = { help: [], warnings: [], counter: null, boundNote: null }

/**
 * The notes under one input of a datastore block, beside the server's help (which states each rule): what the backend
 * would refuse in a typed value, a live byte counter for a typed value, or "checked when the block runs" for a binding
 * (an entity, a block output or the current item, whose value isn't known yet). A read listing its category says its
 * key is still checked when it is bound (LIST_MODE_KEY_NOTE), and nothing for a typed one (hidden). Nothing for
 * another block or another input.
 *
 * SB-9: `foreach` (truthy while the block loops over a list) adds the server's two refusals ahead of Validate: a read
 * listing its category says so under its Read select (DATASTORE_LIST_IN_FOREACH_TEXT), and a read or write whose key,
 * category or value doesn't read the current item says so under its key (DATASTORE_FOREACH_ITEM_UNUSED_TEXT).
 */
export function datastoreFieldNotes(
	nodeType: unknown,
	inputName: unknown,
	bindings: Readonly<Record<string, unknown>> | null | undefined,
	foreach?: unknown
): DatastoreFieldNotes {
	if (!isShuffleDatastoreType(nodeType)) return NONE
	const b = bindings ?? {}
	const write = nodeType !== SHUFFLE_DATASTORE_TYPE.read
	// SB-10: only a write is refused under a key or category named like a secret (a read or delete never is)
	const store = nodeType === SHUFFLE_DATASTORE_TYPE.write
	const looping = !!foreach
	const own = Object.hasOwn(b, String(inputName)) ? b[String(inputName)] : undefined
	const literal = typeof own === "string" ? own : own === undefined || own === null ? "" : null
	const out: DatastoreFieldNotes = { help: [], warnings: [], counter: null, boundNote: null }
	if (inputName === "mode" && !write && looping && isListMode(b)) return { ...NONE, warnings: [DATASTORE_LIST_IN_FOREACH_TEXT] }
	if (inputName === "key") {
		if (!write && isListMode(b)) return literal === null ? { ...NONE, help: [LIST_MODE_KEY_NOTE] } : NONE
		if (looping && !datastoreReadsItem(nodeType, b)) {
			out.warnings.push(DATASTORE_FOREACH_ITEM_UNUSED_TEXT)
			const remedy = datastoreItemRemedy(nodeType)
			if (remedy) out.help.push(remedy)
		}
		if (literal === null) {
			out.boundNote = BOUND_NOTE
			return out
		}
		if (literal.trim()) {
			const cat = Object.hasOwn(b, "category") ? b.category : undefined
			// a typed category (or none: copilot) is checked against; one bound to an entity isn't known yet (null)
			const categoryText = cat === undefined || cat === null ? undefined : typeof cat === "string" ? cat : null
			const problem = keyProblem(literal, categoryText, write, store)
			if (problem) out.warnings.push(problem)
		}
		return out
	}
	if (inputName === "category") {
		if (literal === null) {
			out.boundNote = BOUND_NOTE
			return out
		}
		const { category, problem } = categoryCheck(literal, write, store)
		if (problem) out.warnings.push(problem)
		else if (literal.trim() && category !== null && category !== literal) out.help.push(`Stored as ${category}`)
		return out
	}
	if (inputName === "value" && nodeType === SHUFFLE_DATASTORE_TYPE.write) {
		if (literal === null) {
			out.boundNote = BOUND_NOTE
			return out
		}
		const stats = valueStats(literal)
		out.counter = { bytes: stats.bytes, max: stats.limit, over: stats.over, text: valueCounterText(stats) }
		if (stats.over) out.warnings.push(DATASTORE_VALUE_TOO_LARGE)
		if (stats.empty && typeof own === "string") out.warnings.push(DATASTORE_VALUE_EMPTY)
		if (stats.control) out.warnings.push(DATASTORE_VALUE_CONTROL)
		else if (stats.hidden) out.warnings.push(HIDDEN_CHARS_WARNING)
		if (stats.template) out.warnings.push(DATASTORE_VALUE_TEMPLATE)
		if (stats.secretLike) out.warnings.push(DATASTORE_VALUE_SECRET)
		return out
	}
	return NONE
}

// --- the documentation ------------------------------------------------------------------------------

/** What the docs pane says of the three datastore blocks. */
export const DATASTORE_DOC_POINTS: readonly string[] = [
	"Uses no Shuffle app run: CoPilot reads and writes the customer's datastore through Shuffle's own API, with no app or workflow in between.",
	`Read and Write work inside a for-each, over at most ${MAX_DATASTORE_FOREACH_ITEMS} items: each item is one datastore read or write (a write is one of the run's 25 writes), and the loop stops when Shuffle refuses; listing a category never runs in one. Delete needs approval, so it never runs in one.`,
	`In a for-each, the key must read the current item, or the block is refused: it would read or write the same entry for every item. A write may bind only its value to the item instead, but every item then overwrites the same key and spends one of the run's 25 writes. The key may read the current item only when the list itself isn't fetched data.`,
	"Writes and deletes go only to the copilot category or one starting with copilot_ (stored in lower case), never to a Shuffle workflow's own.",
	`${DATASTORE_UNTRUSTED_ID}.`,
	"What Read returns is whatever the customer's datastore holds, written by Shuffle workflows or people, so its output is untrusted.",
	"A value is plain text or JSON of at most 64 KB.",
	`At most ${MAX_DATASTORE_BLOCKS_PER_RUN} datastore blocks per run.`,
	`Listing a category returns up to ${DATASTORE_LIST_TOP} keys, each value up to ${DATASTORE_ITEM_VALUE_MAX.toLocaleString()} bytes; total and more say when there were more.`
]

export interface DatastoreRecipe {
	title: string
	steps: string[]
}

/** Three ways the datastore helps a playbook, step by step. */
export const DATASTORE_RECIPES: readonly DatastoreRecipe[] = [
	{
		title: "Skip indicators already handled",
		steps: [
			"A Format block builds the key seen:{{1}}, with {{1}} bound to the hash entity (a run input; the IP or domain entity works the same way).",
			"Read One key with the Format block's output as the key, then a Decision on the Read's found: true means a run already handled this indicator, so stop there.",
			"At the end of the playbook, Write the same key (any value, such as a note of what was done) so the next run skips it."
		]
	},
	{
		title: "Allowlist known-good indicators",
		steps: [
			"Keep each known-good value as a key in a copilot_allowlist category (Write it from a playbook, or add it in Shuffle).",
			"Read One key with the indicator (an alert entity) as the key and copilot_allowlist as the category.",
			"A Decision on found: true means the indicator is allowlisted, so skip the response. A key is letters, digits and . _ : @ -, so an IP, a domain or a hash fits; a URL doesn't."
		]
	},
	{
		title: "Already isolated",
		steps: [
			"A Format block builds the key isolated:{{1}}, with {{1}} bound to the host entity (a run input).",
			"Read One key with the Format block's output as the key, then a Decision on found before the Quarantine host block: true means the host is already isolated, so skip it.",
			"After the quarantine, Write the same key, so a second alert on the host skips it. The Read's edited says when it was written.",
			"When the host is released, Delete the key (it needs approval) so the next alert can isolate it again.",
			"A host name holding _ can't be a write key (Shuffle could confuse it with another key's name)."
		]
	}
]
