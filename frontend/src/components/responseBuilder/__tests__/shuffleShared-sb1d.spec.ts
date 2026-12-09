/**
 * SB-1D: a customer whose Shuffle organization is shared with another customer (SB-1), as the pure models read it.
 * - sharedOrgRefusal tells the routes' 409 `shuffle_org_shared` (the server's fixed text) from every other failure.
 * - shuffleShared reads the status's `shared` / `shared_reason` for this customer only: refused, or (opt-in) used.
 * - The Shuffle app reads "Not available for this customer" under Needs setup, with the server's text as its one
 *   note, no "Customer:" note and no Retry; every "any tool" app says the same.
 * - Opt-in mode: the app is ready with the shared note; a workflow list the server left empty because the org is
 *   shared says why (shuffleWorkflowsShared), never "no workflows".
 * - The validate issues `shuffle_org_shared*` are already generic: kept, context-scoped, anchored to their block.
 */
import type { IdentityNode } from "../playbookIdentity"
import type { PlaybookValidationIssue } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { appBucket, buildCatalog, shuffleShared, shuffleWorkflowsShared } from "../catalog"
import IssuesPanel from "../IssuesPanel.vue"
import { SHARED_ORG_CODE, SHARED_ORG_STATUS, SHARED_ORG_TEXT, sharedOrgRefusal, SHUFFLE_APP_ID } from "../shuffle"
import { isCategoryAppId } from "../shuffleCategories"
import { groupIssues, isContextIssue, issueBasis, liveServerIssues, mergeIssues, nodeIssueMarks, parseServerIssues } from "../validationIssues"
import {
	CUSTOMER,
	SHARED,
	SHARED_ALLOWED,
	SHARED_WORKFLOWS,
	sharedRefusal,
	sharedStatus,
	shuffleData,
	shuffleSources,
	shuffleState,
	workflowsAnswer
} from "./fixtures/shuffle"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

/** The refused org, as useCatalog keeps it: the status only, nothing listed. */
function refusedState(over: Parameters<typeof shuffleState>[0] = {}) {
	return shuffleState({
		data: shuffleData(CUSTOMER, { status: sharedStatus(), catalogue: null, workflows: null, environments: null }),
		...over
	})
}

describe("sharedOrgRefusal", () => {
	it("gives the server's message for a 409 shuffle_org_shared", () => {
		expect(sharedOrgRefusal(sharedRefusal())).toBe(SHARED)
		expect(sharedOrgRefusal(sharedRefusal("  A fixed text  "))).toBe("A fixed text")
	})

	it("falls back to the frontend's copy of the text when the message is empty", () => {
		expect(sharedOrgRefusal(sharedRefusal(""))).toBe(SHARED_ORG_TEXT)
		expect(SHARED_ORG_TEXT).toBe(SHARED)
	})

	it("is null for any other failure", () => {
		const inUse = Object.assign(new Error("x"), { response: { status: 409, data: { success: false, message: "in use", code: "in_use" } } })
		const bad = Object.assign(new Error("x"), { response: { status: 502, data: { success: false, message: SHARED, code: SHARED_ORG_CODE } } })
		expect(sharedOrgRefusal(inUse)).toBeNull()
		expect(sharedOrgRefusal(bad)).toBeNull()
		expect(sharedOrgRefusal(new TypeError("boom"))).toBeNull()
		expect(sharedOrgRefusal(null)).toBeNull()
		expect(sharedOrgRefusal({ response: { status: 409, data: "x" } })).toBeNull()
	})
})

describe("shuffleShared", () => {
	it("is null for no customer, another customer's answer and an unshared org", () => {
		expect(shuffleShared(undefined)).toBeNull()
		expect(shuffleShared(refusedState({ customer: null }))).toBeNull()
		expect(shuffleShared(refusedState({ customer: "other" }))).toBeNull()
		expect(shuffleShared(shuffleState())).toBeNull()
	})

	it("reads a refused org with the server's text", () => {
		expect(shuffleShared(refusedState())).toEqual({ text: SHARED, usable: false })
	})

	it("reads the opt-in mode as usable, with its shared_reason", () => {
		const state = shuffleState({ data: shuffleData(CUSTOMER, { status: sharedStatus(true) }) })
		expect(shuffleShared(state)).toEqual({ text: SHARED_ALLOWED, usable: true })
	})

	it("an opt-in org failing for another reason is not read as refused", () => {
		const status = { ...sharedStatus(true), available: false, reason: "Shuffle didn't answer in time" }
		const state = shuffleState({ data: shuffleData(CUSTOMER, { status, catalogue: null, workflows: null }) })
		expect(shuffleShared(state)?.usable).toBe(true)
	})
})

describe("the Shuffle app of a refused org", () => {
	it("reads 'Not available for this customer' under Needs setup, the fixed text its one note, no Retry, nothing listed", () => {
		const model = buildCatalog(shuffleSources({ data: refusedState().data }))
		const app = model.apps.find(a => a.id === SHUFFLE_APP_ID)
		expect(app).toBeDefined()
		expect(app?.status).toBe("not_configured")
		expect(app?.statusText).toBe(SHARED_ORG_STATUS)
		expect(appBucket(app ?? { status: "ready" })).toBe("needs_setup")
		expect(app?.notes).toEqual([SHARED])
		expect(app?.notes.some(n => n.startsWith("Customer:"))).toBe(false)
		expect(app?.retry).toBeNull()
		expect(app?.sharedReason).toBe(SHARED)
		expect(app?.entries).toEqual([])
		expect(app?.statusText).not.toContain("Not available:")
	})

	it("offers a Retry only when a refresh itself failed", () => {
		const model = buildCatalog(shuffleSources({ data: refusedState().data, error: "Timed out after 60 s" }))
		const app = model.apps.find(a => a.id === SHUFFLE_APP_ID)
		expect(app?.retry).toBe("shuffle")
		expect(app?.statusText).toBe(SHARED_ORG_STATUS)
	})

	it("every 'any tool' app says the same, under Needs setup", () => {
		const model = buildCatalog(shuffleSources({ data: refusedState().data }))
		const anyTool = model.apps.filter(a => isCategoryAppId(a.id))
		expect(anyTool.length).toBeGreaterThan(0)
		for (const a of anyTool) {
			expect(a.statusText).toBe(SHARED_ORG_STATUS)
			expect(a.notes).toContain(SHARED)
			expect(a.sharedReason).toBe(SHARED)
			expect(a.retry).toBeNull()
			expect(a.entries).toEqual([])
			expect(appBucket(a)).toBe("needs_setup")
		}
	})

	it("an unshared unavailable org keeps its own 'Not available: <reason>' with a Retry", () => {
		const status = { success: true, message: "x", available: false, reason: "Shuffle didn't answer" }
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { status, catalogue: null, workflows: null }) }))
		const app = model.apps.find(a => a.id === SHUFFLE_APP_ID)
		expect(app?.statusText).toBe("Not available: Shuffle didn't answer")
		expect(app?.retry).toBe("shuffle")
		expect(app?.sharedReason).toBeUndefined()
	})
})

describe("opt-in mode (PLAYBOOKS_SHUFFLE_ALLOW_SHARED_ORG)", () => {
	it("the app is ready and says what CoPilot still does", () => {
		const model = buildCatalog(shuffleSources({ data: shuffleData(CUSTOMER, { status: sharedStatus(true) }) }))
		const app = model.apps.find(a => a.id === SHUFFLE_APP_ID)
		expect(app?.status).toBe("ready")
		expect(app?.notes).toContain(SHARED_ALLOWED)
		expect(app?.sharedReason).toBeUndefined()
	})

	it("shuffleWorkflowsShared: the server's message when the list is empty because the org is shared, else null", () => {
		const shared = shuffleState({
			data: shuffleData(CUSTOMER, {
				status: sharedStatus(true),
				workflows: { success: true, message: SHARED_WORKFLOWS, workflows: [], shared: true }
			})
		})
		expect(shuffleWorkflowsShared(shared)).toBe(SHARED_WORKFLOWS)
		expect(shuffleWorkflowsShared(shuffleState({ data: shuffleData(CUSTOMER, { workflows: workflowsAnswer() }) }))).toBeNull()
		expect(shuffleWorkflowsShared(refusedState())).toBeNull()
		const noMessage = shuffleState({
			data: shuffleData(CUSTOMER, { status: sharedStatus(true), workflows: { success: true, message: "", workflows: [], shared: true } })
		})
		expect(shuffleWorkflowsShared(noMessage)).toBe(SHARED_ALLOWED)
	})
})

describe("the validate issues of a shared org are generic", () => {
	const DEF = {
		type: "shuffle_action_write",
		inputs: [
			{ name: "app_id", label: "Shuffle app", required: true },
			{ name: "action", label: "Action", required: true }
		]
	}
	function block(id: string): IdentityNode {
		return { id, position: { x: 0, y: 0 }, data: { def: DEF, bindings: { app_id: "name:TheHive", action: "create_case" }, name: "open_case" } }
	}
	const ISSUE: PlaybookValidationIssue = { code: "shuffle_org_shared", message: SHARED, severity: "error", node_id: "s1" }

	it("are kept, context-scoped, and anchored to their block with the fixed text", async () => {
		expect(parseServerIssues([{ code: "shuffle_org_shared", message: SHARED, node_id: "s1" }])).toEqual([
			expect.objectContaining({ code: "shuffle_org_shared", message: SHARED, node_id: "s1" })
		])
		expect(isContextIssue("shuffle_org_shared")).toBe(true)
		expect(isContextIssue("shuffle_org_shared_no_cloud")).toBe(true)
		const nodes = [block("s1"), block("s2")]
		const basis = issueBasis(nodes, [])
		const live = liveServerIssues({ source: "validate", issues: [ISSUE], basis }, basis)
		const rows = mergeIssues([], live, nodes)
		const groups = groupIssues(rows, ["s1", "s2"])
		expect(groups).toHaveLength(1)
		expect(groups[0].nodeId).toBe("s1")
		const marks = nodeIssueMarks(live, nodes)
		expect(marks.get("s1")?.items.map(i => i.code)).toEqual(["shuffle_org_shared"])
		expect(marks.has("s2")).toBe(false)
		const w = mount(IssuesPanel, { props: { issues: rows, order: ["s1"] } })
		expect(w.findAll("code.rb-issue-code").map(c => c.text())).toEqual(["shuffle_org_shared"])
		expect(w.text()).toContain(SHARED)
		w.unmount()
	})
})
