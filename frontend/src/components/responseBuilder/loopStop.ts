// RB-7D: what a non-Shuffle for-each says when it stopped early, the run's indicator-lookup budget (its cap's note in a
// loop's `results`, and the line a dry run adds to an intel block), as pure functions (no Vue, no I/O).
//
// The texts below are copies of the server's (backend domain/budgets.py, domain/errors.py, services/executor.py); the
// drift test (__tests__/loopStop-rb7d.spec.ts) reads those files and fails when one moves. They are only used to
// recognise what the server sent; a stop's reason is the server's own fixed text, shown as untrusted text (mustache and
// visibleText at the call site), never rewritten.
import type { Badge, StatusView } from "./blockView"
import { isDryRunData } from "./blockView"
import { formatCount, isForEachShape, isRecord } from "./resultShape"
import { isShuffleType } from "./shuffle"
import { isDatastoreForeachType, isRunCapError, isShuffleForeachType, NOT_SENT_PREFIX } from "./shuffleForeach"

/** The classes of answer that stop any (non-Shuffle) loop: backend errors.py LOOP_STOP_KINDS. */
export const LOOP_STOP_KINDS = ["rate_limited", "not_configured"] as const

/** The lookup cap's fixed text around its limit: backend budgets.py lookup_cap_text (with shuffle.py NOT_SENT_PREFIX). */
export const LOOKUP_CAP_PREFIX = `${NOT_SENT_PREFIX}a run may send at most `
export const LOOKUP_CAP_SUFFIX = " indicators to third-party threat-intel services"

/** The text of a lookup the run's budget refused (nothing was sent): budgets.py lookup_cap_text. */
export function lookupCapText(limit: number): string {
	return `${LOOKUP_CAP_PREFIX}${limit}${LOOKUP_CAP_SUFFIX}`
}

/** budgets.py _LOOKUP_CAP_RE: the cap's text whatever its limit, a loop's note built from it (" — N item(s) not sent") too. */
export const LOOKUP_CAP_RE = /^Not sent: a run may send at most \d+ indicators to third-party threat-intel services/

/** Whether a block's or a row's error is the run's indicator-lookup cap (any limit), or a loop's note built from it. */
export function isLookupCapNote(text: unknown): boolean {
	return typeof text === "string" && LOOKUP_CAP_RE.test(text)
}

/**
 * The prefixes of the other per-run caps a for-each's last `results` row may carry (executor.py _is_cap_note):
 * _WRITE_CAP_ERROR (and _WRITE_CAP_ERROR_BEFORE_SB5), _COMMENT_CAP_ERROR, _WRITE_CAP_NOT_SENT. Matched by prefix, so a
 * new limit in the server's sentence still reads as the cap.
 */
export const WRITE_CAP_PREFIX = "Not run: a run may make at most "
export const COMMENT_CAP_PREFIX = "Not posted: a run may post at most "
export const WRITE_CAP_NOT_SENT_PREFIX = `${NOT_SENT_PREFIX}a run may make at most `

/** Whether a for-each `results` row's error is a per-run cap's note (it stopped the loop), not an item that ran. */
export function isLoopCapNote(text: unknown): boolean {
	if (typeof text !== "string") return false
	if (isLookupCapNote(text) || isRunCapError(text)) return true
	return text.startsWith(WRITE_CAP_PREFIX) || text.startsWith(COMMENT_CAP_PREFIX) || text.startsWith(WRITE_CAP_NOT_SENT_PREFIX)
}

/** A for-each's cap note and the index of its row in `results` (the table's Index column). */
export interface CapNote {
	index: number
	text: string
}

/**
 * The cap's note and its row's index when `parts` names a for-each's `results` list and its last row is one (executor.py
 * appends it last, status "error", and never counts it in count / ok / failed), else null. The row is the server's:
 * shown as it came.
 */
export function capNoteAt(data: unknown, parts: readonly (string | number)[]): CapNote | null {
	if (parts.length !== 1 || parts[0] !== "results" || !isForEachShape(data) || !isRecord(data)) return null
	const rows = data.results
	if (!Array.isArray(rows) || !rows.length) return null
	const last: unknown = rows[rows.length - 1]
	if (!isRecord(last) || last.status !== "error") return null
	return isLoopCapNote(last.error) && typeof last.error === "string" ? { index: rows.length - 1, text: last.error } : null
}

/** The cap's note text alone (see capNoteAt), else null. */
export function capNoteRow(data: unknown, parts: readonly (string | number)[]): string | null {
	return capNoteAt(data, parts)?.text ?? null
}

/** The chip a stopped loop shows (icon and word, never a colour alone). */
export const LOOP_STOP_VIEW: StatusView = { word: "Stopped", icon: "carbon:warning-alt", tone: "warning" }

/** A non-Shuffle loop's `data.stopped` (executor.py RB-7), read defensively. */
export interface LoopStop {
	kind: string
	reason: string
	itemsLeft: number
}

/** A bounded loop (a Shuffle read or a datastore block) says it in its `runs` rows; the server never sets `stopped` there. */
function isBoundedLoop(nodeType: unknown): boolean {
	return isShuffleForeachType(nodeType) || isDatastoreForeachType(nodeType) || isShuffleType(nodeType)
}

/** A loop's stop, or null: a bounded loop, no own `stopped` record, a blank reason, or an items_left that isn't 1 or more. */
export function loopStopOf(nodeType: unknown, data: unknown): LoopStop | null {
	if (!isRecord(data) || isBoundedLoop(nodeType) || !Object.hasOwn(data, "stopped")) return null
	const s = data.stopped
	if (!isRecord(s)) return null
	const kind = Object.hasOwn(s, "kind") ? s.kind : undefined
	const reason = Object.hasOwn(s, "reason") ? s.reason : undefined
	const left = Object.hasOwn(s, "items_left") ? s.items_left : undefined
	if (typeof kind !== "string") return null
	if (typeof reason !== "string" || !reason.trim()) return null
	if (typeof left !== "number" || !Number.isSafeInteger(left) || left < 1) return null
	return { kind, reason, itemsLeft: left }
}

/**
 * "not sent" or "not run", as the server worded it: from its own summary sentence (executor.py "; stopped: <reason>,
 * <N> item(s) not sent|not run"), else from the block's egress (something leaves CoPilot: "not sent"), else "not run",
 * which is always true (those items never ran).
 */
export function loopStopNoun(stop: LoopStop, summary: unknown, egress?: string | null): "not sent" | "not run" {
	if (typeof summary === "string") {
		const head = `; stopped: ${stop.reason}, ${stop.itemsLeft} item(s) `
		if (summary.includes(`${head}not sent`)) return "not sent"
		if (summary.includes(`${head}not run`)) return "not run"
	}
	if (typeof egress === "string" && egress) return "not sent"
	return "not run"
}

/** The Stopped chip and its line ("<reason>, N not sent"), or null when the loop didn't stop early. */
export function loopStopView(
	nodeType: unknown,
	result: { summary?: string | null; data?: unknown } | null | undefined,
	egress?: string | null
): { view: StatusView; text: string } | null {
	if (!result) return null
	const stop = loopStopOf(nodeType, result.data)
	if (!stop) return null
	const noun = loopStopNoun(stop, result.summary, egress)
	return { view: { ...LOOP_STOP_VIEW }, text: `${stop.reason}, ${formatCount(stop.itemsLeft)} ${noun}` }
}

/** The line a dry run adds to an inline indicator lookup: executor.py "; one of the run's {N} indicator lookups". */
export function lookupLineInline(n: number): string {
	return `one of the run's ${n} indicator lookups`
}

/** The same for a for-each: executor.py "each item is one of the run's {N} indicator lookups". */
export function lookupLineForeach(n: number): string {
	return `each item is one of the run's ${n} indicator lookups`
}

/**
 * The dry-run badge beside the egress chip: "One of the run's 50 indicator lookups" (each item's, for a loop), from
 * the server's `data.indicator_lookup_limit` (set only on a dry-run indicator lookup it would not refuse), else null.
 * Whether it reads as a loop's follows the server's own summary (the block's for-each when the dry run ran), so editing
 * the for-each afterwards never makes the badge contradict the summary under it; `looping` is the fallback when the
 * summary carries neither line.
 */
export function lookupBudgetBadge(
	result: { status?: string | null; summary?: string | null; data?: unknown } | null | undefined,
	looping: boolean
): Badge | null {
	// a dry run's preview of this block (`ok` that executed nothing): blockView.isDryRunResult without the sub-playbook
	// rollup, which never carries a lookup limit of its own
	if (!result || result.status !== "ok" || !isDryRunData(result.data)) return null
	const data = result.data
	if (!isRecord(data) || !Object.hasOwn(data, "indicator_lookup_limit")) return null
	const limit = data.indicator_lookup_limit
	if (typeof limit !== "number" || !Number.isSafeInteger(limit) || limit < 1) return null
	let each = looping
	if (typeof result.summary === "string") {
		// the loop's line contains the inline one: test it first
		if (result.summary.includes(lookupLineForeach(limit))) each = true
		else if (result.summary.includes(lookupLineInline(limit))) each = false
	}
	const line = each ? lookupLineForeach(limit) : lookupLineInline(limit)
	return { key: "indicator-lookups", icon: "carbon:meter", tone: "info", word: line.charAt(0).toUpperCase() + line.substring(1) }
}
