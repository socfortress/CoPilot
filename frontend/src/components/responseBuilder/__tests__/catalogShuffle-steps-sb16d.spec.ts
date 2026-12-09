/**
 * SB-16D in the Apps & Actions model: a workflow entry carries the listing's step keys, aligned by index with its
 * steps, so the datapath picker can name each step's result; a workflow listed without them carries none.
 */
import { describe, expect, it } from "vitest"
import { buildCatalog } from "../catalog"
import { CUSTOMER, shuffleData, shuffleSources, WF_CHANGE_KEY, WF_READ_KEY, workflowsWithSteps } from "./fixtures/shuffle"

describe("catalog: a workflow's step keys (SB-16D)", () => {
	it("carries step_keys as stepKeys, aligned with stepsDetail", () => {
		const wf = workflowsWithSteps()
		wf.workflows[0].step_keys = [
			{ key: "Look_up_IP", label: "Look up IP", duplicate_label: false },
			{ key: "Open_case", label: "Open case", duplicate_label: false },
			{ key: "Tag_it", label: "Tag it", duplicate_label: false }
		]
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { workflows: wf }) }))
		const sh = model.byKey.get(WF_READ_KEY)?.meta.shuffle
		expect(sh?.stepKeys).toEqual([
			{ key: "Look_up_IP", label: "Look up IP", duplicate: false },
			{ key: "Open_case", label: "Open case", duplicate: false },
			{ key: "Tag_it", label: "Tag it", duplicate: false }
		])
		expect(sh?.stepKeys?.length).toBe(sh?.stepsDetail?.length)
		expect(sh?.stepsDetail?.[1].label).toBe("Open case")
	})

	it("keeps a bad key's slot as null so the others stay aligned", () => {
		const wf = workflowsWithSteps()
		wf.workflows[0].step_keys = [
			{ key: "Look_up_IP", label: "Look up IP", duplicate_label: false },
			{ key: "a.b", label: "Open case", duplicate_label: false },
			{ key: "Tag_it", label: "Tag it", duplicate_label: false }
		]
		const sh = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { workflows: wf }) })).byKey.get(WF_READ_KEY)?.meta.shuffle
		expect(sh?.stepKeys?.map(k => k?.key ?? null)).toEqual(["Look_up_IP", null, "Tag_it"])
	})

	it("gives a workflow listed without step_keys an empty list", () => {
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { workflows: workflowsWithSteps() }) }))
		expect(model.byKey.get(WF_READ_KEY)?.meta.shuffle?.stepKeys).toEqual([])
		expect(model.byKey.get(WF_CHANGE_KEY)?.meta.shuffle?.stepKeys).toEqual([])
	})
})
