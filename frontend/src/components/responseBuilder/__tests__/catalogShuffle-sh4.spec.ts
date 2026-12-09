/**
 * SH4 in the Apps & Actions model: a workflow entry carries its steps (and counts them when Shuffle sent no count),
 * hidden characters in a step mark the entry, the Shuffle app carries a runs-blocked warning only while the status
 * says so, the runners are listed for the current customer only, and a runner listing failure never degrades the app.
 */
import type { CatalogModel } from "../catalog"
import { describe, expect, it } from "vitest"
import { buildCatalog, entryBadges, shuffleRunners } from "../catalog"
import { isCategoryAppId } from "../shuffleCategories"
import { CUSTOMER, environmentsAnswer, shuffleData, shuffleSources, shuffleState, statusAnswer, WF_CHANGE_KEY, WF_READ_KEY, workflowsWithSteps } from "./fixtures/shuffle"

function shuffleApp(model: CatalogModel) {
	const app = model.apps.find(a => a.id === "shuffle")
	if (!app) throw new Error("no Shuffle app")
	return app
}

describe("catalog: a workflow's steps (SH4)", () => {
	it("carries steps_detail on the workflow entry, counts them when steps is absent, and reads an unknown risk as change", () => {
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { workflows: workflowsWithSteps() }) }))
		const e = model.byKey.get(WF_READ_KEY)
		if (!e) throw new Error("no workflow entry")
		const sh = e.meta.shuffle
		expect(sh?.stepsDetail?.map(s => [s.label, s.app, s.action, s.risk])).toEqual([
			["Look up IP", "OpenCTI", "search", "read"],
			["Open case", "TheHive 5", "create_case", "write"],
			["Tag it", "TheHive 5", "tag", "change"]
		])
		expect(sh?.steps).toBe(3)
		expect(entryBadges(e).find(b => b.key === "steps")?.word).toBe("3 steps")
		// a workflow without steps_detail has none, and keeps its own count
		const other = model.byKey.get(WF_CHANGE_KEY)?.meta.shuffle
		expect(other?.stepsDetail).toEqual([])
		expect(other?.steps).toBe(2)
	})

	it("never badges a workflow weaker than its worst listed step (a stale or missing risk fails closed)", () => {
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { workflows: workflowsWithSteps() }) }))
		// declared read, but one step changes data (its unknown risk reads as change)
		expect(model.byKey.get(WF_READ_KEY)?.meta.shuffle?.risk).toBe("change")
		const wf = workflowsWithSteps()
		wf.workflows[0].steps_detail = [{ label: "Look up IP", app: "OpenCTI", action: "search", risk: "read" }, { label: "", app: "", action: "", risk: "write" }]
		const writes = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { workflows: wf }) }))
		expect(writes.byKey.get(WF_READ_KEY)?.meta.shuffle?.risk).toBe("write")
		expect(writes.byKey.get(WF_READ_KEY)?.meta.shuffle?.stepsDetail?.[1].label).toBe("Unnamed step (Shuffle gave no details)")
	})

	it("keeps Shuffle's own step count when it lists fewer steps than the workflow runs", () => {
		const wf = workflowsWithSteps()
		wf.workflows[0].steps = 80
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { workflows: wf }) }))
		const sh = model.byKey.get(WF_READ_KEY)?.meta.shuffle
		expect(sh?.steps).toBe(80)
		expect(sh?.stepsDetail).toHaveLength(3)
	})

	it("marks hidden characters in a step's text", () => {
		const wf = workflowsWithSteps()
		wf.workflows[0].steps_detail = [{ label: "Look​up", app: "OpenCTI", action: "search", risk: "read" }]
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { workflows: wf }) }))
		expect(model.byKey.get(WF_READ_KEY)?.hiddenChars).toBe(true)
	})
})

describe("catalog: runs blocked (SH4)", () => {
	it("sets the app's warning only when the status is available and runs_blocked", () => {
		const blocked = shuffleData(CUSTOMER, { status: statusAnswer(true, null, { runs_blocked: true, runs_blocked_reason: "Shuffle's licence lapsed" }) })
		const app = shuffleApp(buildCatalog(shuffleSources({ data: blocked })))
		expect(app.warning).toBe("Shuffle is refusing runs: Shuffle's licence lapsed")
		expect(app.status).toBe("ready")
		expect(shuffleApp(buildCatalog(shuffleSources())).warning).toBeNull()
		const off = shuffleData(CUSTOMER, { status: { ...statusAnswer(false, "No org"), runs_blocked: true }, catalogue: null, workflows: null })
		expect(shuffleApp(buildCatalog(shuffleSources({ data: off }))).warning).toBeNull()
	})

	it("other apps carry no warning (SH10: the \"any tool\" apps run through Shuffle, so they carry it too)", () => {
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { status: statusAnswer(true, null, { runs_blocked: true }) }) }))
		expect(model.apps.filter(a => a.id !== "shuffle" && !isCategoryAppId(a.id)).every(a => !a.warning)).toBe(true)
		const anyTool = model.apps.filter(a => isCategoryAppId(a.id))
		expect(anyTool).toHaveLength(10)
		expect(anyTool.every(a => a.warning === "Shuffle is refusing runs for this customer")).toBe(true)
	})
})

describe("catalog: the runners (SH4)", () => {
	it("lists the current customer's runners, and never degrades the app when they couldn't be listed", () => {
		const r = shuffleRunners(shuffleState({ data: shuffleData(CUSTOMER, { environments: environmentsAnswer() }) }))
		expect(r.loaded).toBe(true)
		expect(r.views.map(v => v.name)).toEqual(["Cloud", "onprem-1", "edge"])
		const failed = shuffleState({ data: shuffleData(CUSTOMER, { environmentsError: "Shuffle answered 500" }) })
		expect(shuffleRunners(failed)).toEqual({ views: [], error: "Shuffle answered 500", loaded: false })
		expect(shuffleApp(buildCatalog(shuffleSources({ data: failed.data ?? undefined }))).status).toBe("ready")
	})

	it("never lists another customer's runners", () => {
		const other = shuffleState({ customer: "globex", data: shuffleData(CUSTOMER, { environments: environmentsAnswer() }) })
		expect(shuffleRunners(other)).toEqual({ views: [], error: null, loaded: false })
		expect(shuffleRunners(undefined).views).toEqual([])
	})
})
