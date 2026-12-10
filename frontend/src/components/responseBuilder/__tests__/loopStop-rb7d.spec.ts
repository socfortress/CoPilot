/**
 * RB-7D: a non-Shuffle loop's stop (`data.stopped`), the run's indicator-lookup cap note and the dry-run lookup line,
 * as pure functions; and the copies of the backend's texts (budgets.py, errors.py, executor.py, outputs.py), read from
 * those files so a reword there fails here.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { describe, expect, it } from "vitest"
import {
	capNoteAt,
	capNoteRow,
	COMMENT_CAP_PREFIX,
	isLookupCapNote,
	isLoopCapNote,
	LOOKUP_CAP_PREFIX,
	LOOKUP_CAP_RE,
	LOOKUP_CAP_SUFFIX,
	lookupBudgetBadge,
	lookupCapText,
	lookupLineForeach,
	lookupLineInline,
	LOOP_STOP_KINDS,
	loopStopNoun,
	loopStopOf,
	loopStopView,
	WRITE_CAP_NOT_SENT_PREFIX,
	WRITE_CAP_PREFIX
} from "../loopStop"
import { RUN_CAP_REACHED } from "../shuffleForeach"

const PLAYBOOKS = join(__dirname, "../../../../../backend/app/playbooks")
const BUDGETS_PY = readFileSync(join(PLAYBOOKS, "domain/budgets.py"), "utf8").replace(/\r\n/g, "\n")
const SHUFFLE_PY = readFileSync(join(PLAYBOOKS, "domain/shuffle.py"), "utf8").replace(/\r\n/g, "\n")
const ERRORS_PY = readFileSync(join(PLAYBOOKS, "domain/errors.py"), "utf8").replace(/\r\n/g, "\n")
const OUTPUTS_PY = readFileSync(join(PLAYBOOKS, "domain/outputs.py"), "utf8").replace(/\r\n/g, "\n")
const EXECUTOR_PY = readFileSync(join(PLAYBOOKS, "services/executor.py"), "utf8").replace(/\r\n/g, "\n")

const RATE = "VirusTotal is limiting CoPilot's requests; try again later"

describe("rB-7D the copies follow the backend", () => {
	it("lookupCapText is budgets.py lookup_cap_text, with shuffle.py NOT_SENT_PREFIX", () => {
		const prefix = SHUFFLE_PY.match(/^NOT_SENT_PREFIX\s*=\s*"([^"\n]*)"/m)
		expect(prefix, "NOT_SENT_PREFIX in shuffle.py").not.toBeNull()
		const body = BUDGETS_PY.match(/return f"\{NOT_SENT_PREFIX\}([^"\n]*)"/)
		expect(body, "lookup_cap_text's f-string in budgets.py").not.toBeNull()
		const built = `${prefix?.[1]}${body?.[1]}`.replace("{limit}", "50")
		expect(lookupCapText(50)).toBe(built)
		expect(`${LOOKUP_CAP_PREFIX}50${LOOKUP_CAP_SUFFIX}`).toBe(built)
	})

	it("lOOKUP_CAP_RE is budgets.py _LOOKUP_CAP_RE", () => {
		const m = BUDGETS_PY.match(/_LOOKUP_CAP_RE = re\.compile\(r"([^"\n]*)"\)/)
		expect(m, "_LOOKUP_CAP_RE in budgets.py").not.toBeNull()
		expect(LOOKUP_CAP_RE.source).toBe(m?.[1])
	})

	it("lOOP_STOP_KINDS is errors.py LOOP_STOP_KINDS", () => {
		const m = ERRORS_PY.match(/^LOOP_STOP_KINDS[^=]*=\s*\(([^)]*)\)/m)
		expect(m, "LOOP_STOP_KINDS in errors.py").not.toBeNull()
		const kinds = [...(m?.[1] ?? "").matchAll(/"([^"]+)"/g)].map(x => x[1])
		expect([...LOOP_STOP_KINDS]).toEqual(kinds)
	})

	it("executor.py still words the dry-run lookup lines and the stop sentence this way", () => {
		expect(EXECUTOR_PY).toContain("one of the run's {lookup_limit} indicator lookups")
		expect(EXECUTOR_PY).toContain("each item is one of the run's {lookup_limit} indicator lookups")
		expect(lookupLineInline(50)).toBe("one of the run's {lookup_limit} indicator lookups".replace("{lookup_limit}", "50"))
		expect(lookupLineForeach(7)).toBe("each item is one of the run's {lookup_limit} indicator lookups".replace("{lookup_limit}", "7"))
		expect(EXECUTOR_PY).toContain("; stopped: {stop_reason}, {stop_left} item(s) {noun}")
		expect(EXECUTOR_PY).toContain('noun = "not sent" if (bounded or getattr(node_type, "egress", None)) else "not run"')
		expect(EXECUTOR_PY).toContain('data["stopped"] = {"kind": stop_kind, "reason": stop_reason, "items_left": stop_left}')
		expect(EXECUTOR_PY).toContain('data["indicator_lookup_limit"] = lookup_limit')
	})

	it("executor.py's other cap texts start with the prefixes isLoopCapNote reads", () => {
		const write = EXECUTOR_PY.match(/^_WRITE_CAP_ERROR = f"([^"\n]*)"/m)
		const before = EXECUTOR_PY.match(/^_WRITE_CAP_ERROR_BEFORE_SB5 = f"([^"\n]*)"/m)
		const comment = EXECUTOR_PY.match(/^_COMMENT_CAP_ERROR = f"([^"\n]*)"/m)
		const notSent = EXECUTOR_PY.match(/^_WRITE_CAP_NOT_SENT = \(\s*f"\{shuffle_rules\.NOT_SENT_PREFIX\}([^"\n]*)"/m)
		expect(write?.[1].startsWith(WRITE_CAP_PREFIX)).toBe(true)
		expect(before?.[1].startsWith(WRITE_CAP_PREFIX)).toBe(true)
		expect(comment?.[1].startsWith(COMMENT_CAP_PREFIX)).toBe(true)
		expect(`Not sent: ${notSent?.[1] ?? ""}`.startsWith(WRITE_CAP_NOT_SENT_PREFIX)).toBe(true)
		// and _is_cap_note still lists them, the lookup cap included
		expect(EXECUTOR_PY).toContain("if is_lookup_cap_text(error):")
		expect(EXECUTOR_PY).toMatch(/\(_WRITE_CAP_ERROR, _WRITE_CAP_ERROR_BEFORE_SB5, _WRITE_CAP_NOT_SENT, _COMMENT_CAP_ERROR, shuffle_rules\.RUN_CAP_REACHED\)/)
	})

	it("outputs.py declares the four stopped paths, each 'Not on Shuffle blocks'", () => {
		for (const path of ["stopped", "stopped.kind", "stopped.reason", "stopped.items_left"]) {
			expect(OUTPUTS_PY, path).toMatch(new RegExp(String.raw`_out\(\s*"${path.replace(".", "\\.")}",\s*"[a-z]+",\s*"Not on Shuffle blocks`))
		}
	})
})

describe("rB-7D loopStopOf / loopStopView", () => {
	const stopped = (over: Record<string, unknown> = {}) => ({ stopped: { kind: "rate_limited", reason: RATE, items_left: 3, ...over } })

	it("reads a VirusTotal loop's stop with the server's 'not sent' sentence", () => {
		const result = { summary: `Ran 2 time(s) over 2 of 5 items — 1 ok, 1 failed; stopped: ${RATE}, 3 item(s) not sent`, data: stopped() }
		expect(loopStopOf("virustotal_ioc", result.data)).toEqual({ kind: "rate_limited", reason: RATE, itemsLeft: 3 })
		const v = loopStopView("virustotal_ioc", result)
		expect(v?.text).toBe(`${RATE}, 3 not sent`)
		expect(v?.view).toEqual({ word: "Stopped", icon: "carbon:warning-alt", tone: "warning" })
	})

	it("says 'not run' when the server's sentence does (a block without egress)", () => {
		const reason = "CoPilot is not configured for this app"
		const result = { summary: `Ran 1 time(s); stopped: ${reason}, 4 item(s) not run`, data: stopped({ kind: "not_configured", reason, items_left: 4 }) }
		expect(loopStopView("some_read", result, "indicator")?.text).toBe(`${reason}, 4 not run`)
	})

	it("falls back on the block's egress, then on 'not run'", () => {
		const stop = { kind: "rate_limited", reason: RATE, itemsLeft: 3 }
		expect(loopStopNoun(stop, "", "indicator")).toBe("not sent")
		expect(loopStopNoun(stop, null, null)).toBe("not run")
		expect(loopStopNoun(stop, undefined)).toBe("not run")
		expect(loopStopView("virustotal_ioc", { data: stopped() }, "indicator")?.text).toBe(`${RATE}, 3 not sent`)
		expect(loopStopView("virustotal_ioc", { data: stopped() })?.text).toBe(`${RATE}, 3 not run`)
	})

	it("formats a large count with separators", () => {
		expect(loopStopView("virustotal_ioc", { data: stopped({ items_left: 1234 }) }, "indicator")?.text).toBe(`${RATE}, 1,234 not sent`)
	})

	it("is null for a Shuffle or datastore loop, whatever the data says", () => {
		for (const t of ["shuffle_action_read", "shuffle_workflow_read", "shuffle_datastore_read", "shuffle_datastore_write", "shuffle_action_write"]) {
			expect(loopStopOf(t, stopped()), t).toBeNull()
			expect(loopStopView(t, { data: stopped() }), t).toBeNull()
		}
	})

	it("is null for a missing, inherited, array or null stopped", () => {
		expect(loopStopOf("virustotal_ioc", {})).toBeNull()
		expect(loopStopOf("virustotal_ioc", Object.create(stopped()))).toBeNull()
		expect(loopStopOf("virustotal_ioc", { stopped: [RATE] })).toBeNull()
		expect(loopStopOf("virustotal_ioc", { stopped: null })).toBeNull()
		expect(loopStopOf("virustotal_ioc", null)).toBeNull()
		expect(loopStopOf("virustotal_ioc", [stopped()])).toBeNull()
		expect(loopStopView("virustotal_ioc", null)).toBeNull()
	})

	it("is null for a blank reason, a non-string kind or an items_left that isn't a whole number of 1 or more", () => {
		expect(loopStopOf("virustotal_ioc", stopped({ reason: "  " }))).toBeNull()
		expect(loopStopOf("virustotal_ioc", stopped({ reason: 7 }))).toBeNull()
		expect(loopStopOf("virustotal_ioc", stopped({ kind: 1 }))).toBeNull()
		for (const left of [0, -1, 1.5, "3", true, null, Number.NaN]) {
			expect(loopStopOf("virustotal_ioc", stopped({ items_left: left })), String(left)).toBeNull()
		}
	})

	it("keeps an unknown kind (forward compatible) and a hidden character in the reason (visibleText marks it)", () => {
		expect(loopStopOf("virustotal_ioc", stopped({ kind: "new_kind" }))?.kind).toBe("new_kind")
		const hidden = "limit\u202Ereached"
		expect(loopStopView("virustotal_ioc", { data: stopped({ reason: hidden }) })?.text).toContain("\u202E")
	})
})

describe("rB-7D the cap notes", () => {
	it("isLookupCapNote reads the bare text and the loop note, any limit", () => {
		expect(isLookupCapNote(lookupCapText(50))).toBe(true)
		expect(isLookupCapNote(`${lookupCapText(7)} — 3 item(s) not sent`)).toBe(true)
		expect(isLookupCapNote(RATE)).toBe(false)
		expect(isLookupCapNote("Not sent: x")).toBe(false)
		expect(isLookupCapNote(null)).toBe(false)
	})

	it("isLoopCapNote reads every per-run cap, never a rate-limit text", () => {
		const caps = [
			lookupCapText(50),
			`${lookupCapText(50)} — 2 item(s) not sent`,
			"Not run: a run may make at most 25 writes (to its alert, its cases and Shuffle)",
			"Not run: a run may make at most 25 writes to its alert and cases",
			"Not posted: a run may post at most 10 comments (they are customer-visible)",
			"Not sent: a run may make at most 25 writes (to its alert, its cases and Shuffle)",
			`${RUN_CAP_REACHED} — 4 item(s) not sent`
		]
		for (const c of caps) expect(isLoopCapNote(c), c).toBe(true)
		for (const c of [RATE, null, undefined, 3, "Not sent: x", ""]) expect(isLoopCapNote(c), String(c)).toBe(false)
	})

	const forEach = (rows: unknown[]) => ({ count: 2, ok: 2, failed: 0, items: [{}, {}], results: rows })
	const okRow = { status: "ok", summary: "VirusTotal: 0/90", error: null }
	const capRow = { status: "error", summary: "", error: `${lookupCapText(50)} — 3 item(s) not sent` }

	it("capNoteRow finds the last results row of a for-each only", () => {
		expect(capNoteRow(forEach([okRow, okRow, capRow]), ["results"])).toBe(capRow.error)
		expect(capNoteRow(forEach([capRow, okRow]), ["results"])).toBeNull()
		expect(capNoteRow(forEach([okRow, capRow]), ["items"])).toBeNull()
		expect(capNoteRow(forEach([okRow, capRow]), ["results", 0])).toBeNull()
		expect(capNoteRow({ results: [okRow, capRow] }, ["results"])).toBeNull()
		expect(capNoteRow(forEach([okRow, { ...capRow, status: "ok" }]), ["results"])).toBeNull()
		expect(capNoteRow(forEach([okRow, { status: "error", summary: "", error: RATE }]), ["results"])).toBeNull()
		expect(capNoteRow(forEach([]), ["results"])).toBeNull()
	})
})

describe("rB-7D lookupBudgetBadge", () => {
	const dry = (data: Record<string, unknown>, status = "ok") => ({ status, data: { dry_run: true, ...data } })

	it("words an inline and a for-each lookup", () => {
		expect(lookupBudgetBadge(dry({ indicator_lookup_limit: 50 }), false)).toEqual({
			key: "indicator-lookups",
			icon: "carbon:meter",
			tone: "info",
			word: "One of the run's 50 indicator lookups"
		})
		expect(lookupBudgetBadge(dry({ indicator_lookup_limit: 50 }), true)?.word).toBe("Each item is one of the run's 50 indicator lookups")
	})

	it("is null for a live result, a non-ok one, or a missing, zero, negative, fractional or boolean limit", () => {
		expect(lookupBudgetBadge({ status: "ok", data: { indicator_lookup_limit: 50 } }, false)).toBeNull()
		expect(lookupBudgetBadge(dry({ indicator_lookup_limit: 50 }, "error"), false)).toBeNull()
		for (const limit of [undefined, 0, -3, 1.5, true, "50"]) {
			expect(lookupBudgetBadge(dry(limit === undefined ? {} : { indicator_lookup_limit: limit }), false), String(limit)).toBeNull()
		}
		expect(lookupBudgetBadge(null, false)).toBeNull()
	})
})

describe("rB-7D review fixes: capNoteAt and the badge read from the summary", () => {
	const ok = { status: "ok", summary: "VirusTotal: 0/90", error: null }
	const cap = { status: "error", summary: "", error: `${lookupCapText(50)} — 3 item(s) not sent` }
	const loop = (results: unknown[]) => ({ count: results.length - 1, ok: results.length - 1, failed: 0, items: Array.from({ length: results.length - 1 }, () => ({})), results })

	it("capNoteAt names the cap's row by its index in results", () => {
		expect(capNoteAt(loop([ok, ok, cap]), ["results"])).toEqual({ index: 2, text: cap.error })
		expect(capNoteAt(loop([ok, cap]), ["items"])).toBeNull()
		expect(capNoteAt(loop([cap, ok]), ["results"])).toBeNull()
	})

	const dry = (summary: string | null) => ({ status: "ok", summary, data: { dry_run: true, indicator_lookup_limit: 50 } })

	it("the loop's line in the summary wins over the canvas's for-each, and the inline line too", () => {
		const each = "Dry run — would execute; would run once per item, at most 200; each item is one of the run's 50 indicator lookups"
		const one = "Dry run — would execute; one of the run's 50 indicator lookups"
		expect(lookupBudgetBadge(dry(each), false)?.word).toBe("Each item is one of the run's 50 indicator lookups")
		expect(lookupBudgetBadge(dry(one), true)?.word).toBe("One of the run's 50 indicator lookups")
	})

	it("falls back to the for-each flag when the summary carries neither line", () => {
		expect(lookupBudgetBadge(dry("Dry run — would execute"), true)?.word).toBe("Each item is one of the run's 50 indicator lookups")
		expect(lookupBudgetBadge(dry(null), false)?.word).toBe("One of the run's 50 indicator lookups")
	})
})
