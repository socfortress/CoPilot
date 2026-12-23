/**
 * RB-41: the top bar's notice stack, as pure functions. Most severe first; one notice expanded under a 900px window and
 * two from there (the run-unavailable notice takes a place); the rest folded behind one line that names every one of
 * them in full; the run's two banners counted from the same models they render.
 */
import type { Banner } from "../workspace"
import type { PlaybookNodeRun, PlaybookRunStatusResponse } from "@/types/playbooks.d"
import { describe, expect, it } from "vitest"
import {
	collectNotices,
	foldedSummary,
	foldedTone,
	nameMaxRows,
	newlyFolded,
	NOTICE_ORDER,
	NOTICE_TITLE,
	noticeBudget,
	noticeRows,
	planNotices,
	recoveryModel,
	TALL_WINDOW,
	waitingModel
} from "../noticeStack"
import { interruptedBanner } from "../runRecovery"
import { waitingBanner } from "../runState"

const B = (kind: Banner["kind"], text = `${kind} text`): Banner => ({ kind, text })

function status(over: Partial<PlaybookRunStatusResponse>): PlaybookRunStatusResponse {
	const base: PlaybookRunStatusResponse = {
		success: true,
		run_id: "r1",
		status: "running",
		dry_run: false,
		mode: "live",
		simulated: false,
		node_count: 1,
		ok_count: 0,
		nodes: []
	}
	return { ...base, ...over }
}

const interrupted = status({ status: "interrupted", interrupted_by: "restart", can_resume: true, needs_settle: [], still_finishing: [] })
const awaitingNode: PlaybookNodeRun = { node_id: "q1", node_type: "velociraptor_quarantine", status: "awaiting_approval", summary: "" }
const awaiting = status({ status: "awaiting_approval", nodes: [awaitingNode] })

describe("noticeStack: order (RB-41)", () => {
	it("sorts most severe first", () => {
		expect(NOTICE_ORDER).toEqual(["simulated-run-live", "recovery", "waiting", "actions", "simulated-run", "artifacts", "simulate"])
		const list = collectNotices({
			banners: [B("simulate"), B("artifacts"), B("simulated-run"), B("actions"), B("simulated-run-live")],
			recovery: { headline: "Interrupted by a restart" },
			waiting: { title: "Waiting for approval" }
		})
		expect(list.map(n => n.kind)).toEqual(["simulated-run-live", "recovery", "waiting", "actions", "simulated-run", "artifacts", "simulate"])
	})

	it("names a banner by its kind and the run's two by their own headline, keeping the banner itself", () => {
		const list = collectNotices({ banners: [B("simulate")], recovery: { headline: "Timed out" }, waiting: null })
		expect(list.map(n => n.title)).toEqual(["Timed out", NOTICE_TITLE.simulate])
		expect(list[1].banner).toEqual(B("simulate"))
		expect(list[0].banner).toBeNull()
		expect(list.map(n => n.key)).toEqual(["recovery", "b-simulate"])
	})

	it("keeps two banners of one kind in their order, with distinct keys", () => {
		const list = collectNotices({ banners: [B("actions", "one"), B("actions", "two")], recovery: null, waiting: null })
		expect(list.map(n => n.banner?.text)).toEqual(["one", "two"])
		expect(new Set(list.map(n => n.key)).size).toBe(2)
		expect(list.map(n => n.key)).toEqual(["b-actions", "b-actions-2"])
	})

	it("a banner's key is its kind, not its place: another banner coming or going never renames it", () => {
		const both = collectNotices({ banners: [B("simulate"), B("simulated-run")], recovery: null, waiting: null })
		const alone = collectNotices({ banners: [B("simulated-run")], recovery: null, waiting: null })
		expect(both.find(n => n.kind === "simulated-run")?.key).toBe("b-simulated-run")
		expect(alone[0].key).toBe("b-simulated-run")
	})
})

describe("noticeStack: budget (RB-41)", () => {
	it("one expanded on a short window, two from 900px, two when not measured", () => {
		expect(TALL_WINDOW).toBe(900)
		expect(noticeBudget(768, false)).toBe(1)
		expect(noticeBudget(899, false)).toBe(1)
		expect(noticeBudget(900, false)).toBe(2)
		expect(noticeBudget(1000, false)).toBe(2)
		expect(noticeBudget(0, false)).toBe(2)
	})

	it("the run-unavailable notice takes one place, never below none", () => {
		expect(noticeBudget(1000, true)).toBe(1)
		expect(noticeBudget(768, true)).toBe(0)
	})

	it("splits the list into the shown and the folded, nothing dropped", () => {
		const list = collectNotices({ banners: [B("artifacts"), B("actions")], recovery: { headline: "Run interrupted" }, waiting: null })
		const one = planNotices(list, 1)
		expect(one.shown.map(n => n.kind)).toEqual(["recovery"])
		expect(one.folded.map(n => n.kind)).toEqual(["actions", "artifacts"])
		const none = planNotices(list, 0)
		expect(none.shown).toEqual([])
		expect(none.folded).toHaveLength(3)
		const all = planNotices(list, 5)
		expect(all.shown).toHaveLength(3)
		expect(all.folded).toEqual([])
	})

	it("what only informs folds whatever the room, and never takes a severe notice's place", () => {
		const list = collectNotices({
			banners: [B("simulate"), B("simulated-run"), B("actions")],
			recovery: null,
			waiting: { title: "Waiting for approval" }
		})
		const plan = planNotices(list, 1)
		expect(plan.shown.map(n => n.kind)).toEqual(["actions"])
		expect(plan.folded.map(n => n.kind)).toEqual(["waiting", "simulated-run", "simulate"])
	})

	it("alone, a plain banner is one line already and stays open; the waiting run's folds", () => {
		const banner = collectNotices({ banners: [B("simulate")], recovery: null, waiting: null })
		expect(planNotices(banner, 1).folded).toEqual([])
		const waiting = collectNotices({ banners: [], recovery: null, waiting: { title: "Waiting for approval" } })
		expect(planNotices(waiting, 2).folded.map(n => n.kind)).toEqual(["waiting"])
	})
})

describe("noticeStack: the folded line (RB-41)", () => {
	it("names every folded notice in full, with the right plural", () => {
		expect(foldedSummary([])).toBe("")
		expect(foldedSummary([{ title: "Simulated run" }])).toBe("1 more notice: Simulated run")
		expect(foldedSummary([{ title: "Simulated run" }, { title: "Simulation mode" }])).toBe("2 more notices: Simulated run · Simulation mode")
		// nothing shown above it: not "more"
		expect(foldedSummary([{ title: "Simulated run" }], false)).toBe("1 notice: Simulated run")
		const long = "A".repeat(300)
		expect(foldedSummary([{ title: long }, { title: "B" }])).toContain(long)
	})
})

describe("noticeStack: the run's banner models (RB-41)", () => {
	const label = (id: string) => `label ${id}`

	it("recoveryModel is null while the run is unavailable or for another run", () => {
		expect(recoveryModel(interrupted, "r1", true, label)).toBeNull()
		expect(recoveryModel(interrupted, "r2", false, label)).toBeNull()
		expect(recoveryModel(null, "r1", false, label)).toBeNull()
		expect(recoveryModel(undefined, "r1", false, label)).toBeNull()
	})

	it("recoveryModel otherwise equals interruptedBanner", () => {
		expect(recoveryModel(interrupted, "r1", false, label)).toEqual(interruptedBanner(interrupted, label))
		expect(recoveryModel(interrupted, "r1", false, label)).not.toBeNull()
		expect(recoveryModel(status({ status: "completed" }), "r1", false, label)).toBeNull()
	})

	it("waitingModel is null while the run is unavailable or for another run, else waitingBanner's", () => {
		expect(waitingModel(awaiting, "r1", true)).toBeNull()
		expect(waitingModel(awaiting, "r2", false)).toBeNull()
		expect(waitingModel(undefined, undefined, false)).toBeNull()
		expect(waitingModel(awaiting, "r1", false)).toEqual(waitingBanner(awaiting, "r1"))
		expect(waitingModel(awaiting, "r1", false)?.title).toBe("Waiting for approval")
	})
})

describe("noticeStack: an urgent notice and one keyed list (RB-41 review)", () => {
	const list = (failed: boolean) =>
		collectNotices({
			banners: [B("simulate"), B("simulated-run-live")],
			recovery: null,
			waiting: { title: "Waiting for approval" },
			waitingReadFailed: failed
		})

	it("a waiting run whose read failed is first and always shown, taking none of the budget", () => {
		const urgent = list(true)
		expect(urgent.map(n => [n.kind, n.urgent])).toEqual([
			["waiting", true],
			["simulated-run-live", false],
			["simulate", false]
		])
		// at 768px (one place): the failed read and the most severe notice both stay expanded
		const plan = planNotices(urgent, noticeBudget(768, false))
		expect(plan.shown.map(n => n.kind)).toEqual(["waiting", "simulated-run-live"])
		expect(plan.folded.map(n => n.kind)).toEqual(["simulate"])
		// even with no place at all, an alert is never folded
		expect(planNotices(urgent, 0).shown.map(n => n.kind)).toEqual(["waiting"])
	})

	it("a waiting run read fine is ranked as usual and may fold", () => {
		const calm = list(false)
		expect(calm.every(n => !n.urgent)).toBe(true)
		expect(planNotices(calm, 1).folded.map(n => n.kind)).toEqual(["waiting", "simulate"])
	})

	it("the rows read shown, the disclosure line, then the folded notices; a notice keeps its key either way", () => {
		const calm = list(false)
		const rows = noticeRows(planNotices(calm, 1))
		expect(rows.map(r => [r.key, r.folded])).toEqual([
			["b-simulated-run-live", false],
			["more", false],
			["waiting", true],
			["b-simulate", true]
		])
		// a read that fails opens the waiting run's, under the same key
		expect(noticeRows(planNotices(list(true), 1)).find(r => r.key === "waiting")?.folded).toBe(false)
		// nothing folded: no disclosure line
		const severe = collectNotices({ banners: [B("simulated-run-live"), B("actions")], recovery: null, waiting: null })
		expect(noticeRows(planNotices(severe, 5)).some(r => r.key === "more")).toBe(false)
		expect(noticeRows({ shown: [], folded: [] })).toEqual([])
	})

	it("newlyFolded names the notices that just folded", () => {
		expect(newlyFolded(["b-simulate"], ["waiting", "b-simulate"])).toEqual(["waiting"])
		expect(newlyFolded([], [])).toEqual([])
		expect(newlyFolded(["waiting"], ["waiting"])).toEqual([])
	})

	it("the folded line takes its most severe folded notice's tone", () => {
		expect(foldedTone([])).toBeNull()
		expect(foldedTone([{ kind: "simulate" }, { kind: "waiting" }])).toBe("warning")
		expect(foldedTone([{ kind: "simulate" }, { kind: "actions" }])).toBe("error")
		expect(foldedTone([{ kind: "simulated-run-live" }])).toBe("error")
	})

	it("the name takes two rows under 900px, four from there or unmeasured", () => {
		expect(nameMaxRows(768)).toBe(2)
		expect(nameMaxRows(899)).toBe(2)
		expect(nameMaxRows(900)).toBe(4)
		expect(nameMaxRows(0)).toBe(4)
	})

	it("at 768px the common state (a waiting run, a simulated run, simulation mode) is one line", () => {
		// what keeps the canvas tall there; the 50svh cap itself is the browser check's (TopBar's .rb-topbar)
		const plan = planNotices(
			collectNotices({ banners: [B("simulate"), B("simulated-run")], recovery: null, waiting: { title: "Waiting for approval" } }),
			noticeBudget(768, false)
		)
		expect(plan.shown).toEqual([])
		expect(plan.folded.map(n => n.kind)).toEqual(["waiting", "simulated-run", "simulate"])
	})
})
