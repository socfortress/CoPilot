/**
 * SBD-2: a queued Shuffle workflow change's approval card shows where the workflow sends CoPilot's arguments (SB-2's
 * `dest_keys` route lines, each Shuffle's text in a <bdi>, never cut) and when Shuffle last edited it; a `dest_keys`
 * drift row is labelled as the backend names it and its values are listed one route per line.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { DRIFT_FIELD_LABELS, driftRows, routeList } from "../approvalCard"
import ApprovalCard from "../ApprovalCard.vue"
import NodeCards from "../NodeCards.vue"
import {
	DEST_MORE_ROUTES,
	MORE_ROUTES_TEXT,
	NO_ROUTES_TEXT,
	NOT_RECORDED,
	ROUTES_LABEL,
	shuffleSnapshotView,
	WORKFLOW_EDITED_LABEL,
	workflowRoutes
} from "../shuffle"
import ShuffleApprovalTarget from "../ShuffleApprovalTarget.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const DEST_LABEL = "Where the workflow sends CoPilot's arguments (an address, recipient, URL or header)"
const ROUTE_A = "argument ip → url (step Block)"
const ROUTE_B = "the whole argument → body (step Post)"

// The flat shape backend domain/shuffle.py:workflow_snapshot writes (SH3 + SB-2).
const WORKFLOW = {
	kind: "shuffle_workflow",
	org_ref: "0123456789ab",
	workflow_id: "wf-9",
	workflow_name: "Contain host",
	workflow_edited: 1732442400,
	risk: "change",
	workflow_definition: "9c0d1e2f3a4b5c6d",
	workflow_steps: [{ label: "Block", app: "Fortinet", action: "block_ip", risk: "change" }],
	step_count: 1,
	dest_keys: [ROUTE_A, ROUTE_B],
	captured_at: "2026-11-24T10:00:00+00:00"
}

function view(snap: Record<string, unknown>) {
	const v = shuffleSnapshotView({ target_snapshot: snap })
	if (!v || v.kind !== "workflow") throw new Error("no workflow view")
	return v
}

function target(snap: Record<string, unknown>) {
	return mount(ShuffleApprovalTarget, { props: { view: view(snap) } })
}

function ctx(over: Record<string, unknown> = {}) {
	return {
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: (): ApprovalNotice | null => null,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		respondPrompt: vi.fn(),
		lastPollAt: ref(Date.now()),
		runStatus: ref(null),
		pollLost: ref(false),
		refreshRun: vi.fn(),
		...over
	}
}

function awaiting(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "s1",
		node_type: "shuffle_workflow_change",
		status: "awaiting_approval",
		summary: "",
		approval_expires_in_seconds: 600,
		can_decide: true,
		target_snapshot: WORKFLOW,
		data: { pending_inputs: { workflow_id: "wf-9", argument: { ip: "1.2.3.4" } } },
		...over
	}
}

function card(c: Record<string, unknown>) {
	return mount(ApprovalCard, { props: { nodeId: "s1", result: awaiting(), risk: "change", untrusted: [] }, global: { provide: { [BuilderKey]: c } } })
}

function driftNotice(diff: Record<string, unknown>): ApprovalNotice {
	return {
		kind: "drift",
		message: "The workflow changed in Shuffle since it was queued.",
		rows: driftRows(diff),
		fingerprint: "0123456789abcdef",
		attempt: { runId: "r1", nodeId: "s1", selfApprove: false }
	}
}

describe("workflowRoutes / shuffleSnapshotView: a workflow's routes and edited stamp (SBD-2)", () => {
	it("lists the recorded routes as sent", () => {
		const v = view(WORKFLOW)
		expect(v.routes).toEqual([ROUTE_A, ROUTE_B])
		expect(v.routesMore).toBe(false)
	})

	it("takes the 'more routes not shown' marker off the 50 kept routes", () => {
		const lines = Array.from({ length: 50 }, (_, i) => `argument k${i} → url (step S${i})`)
		const r = workflowRoutes([...lines, DEST_MORE_ROUTES])
		expect(r.routes).toEqual(lines)
		expect(r.routes).toHaveLength(50)
		expect(r.routes).not.toContain(DEST_MORE_ROUTES)
		expect(r.more).toBe(true)
	})

	it("reads [] as none found, a missing list as not recorded, and drops non-strings and blanks", () => {
		expect(view({ ...WORKFLOW, dest_keys: [] }).routes).toEqual([])
		const { dest_keys: _gone, ...noRoutes } = WORKFLOW
		expect(view(noRoutes).routes).toBeNull()
		expect(view({ ...WORKFLOW, dest_keys: null }).routes).toBeNull()
		expect(workflowRoutes([ROUTE_A, 7, "", "  ", null, ROUTE_B])).toEqual({ routes: [ROUTE_A, ROUTE_B], more: false })
	})

	it("reads workflow_edited in seconds or milliseconds as a date, other text as itself", () => {
		expect(view(WORKFLOW).edited?.utc).toBe("2024-11-24T10:00:00.000Z")
		expect(view({ ...WORKFLOW, workflow_edited: 1732442400000 }).edited?.utc).toBe("2024-11-24T10:00:00.000Z")
		const text = view({ ...WORKFLOW, workflow_edited: "yesterday" })
		expect(text.edited).toBeNull()
		expect(text.editedRaw).toBe("yesterday")
		const none = view({ ...WORKFLOW, workflow_edited: null })
		expect(none.edited).toBeNull()
		expect(none.editedRaw).toBe("")
	})
})

describe("shuffleApprovalTarget: a workflow's routes and edited stamp (SBD-2)", () => {
	it("lists each route in a bdi and shows the edited time with UTC in its title", () => {
		const w = target(WORKFLOW)
		expect(w.text()).toContain(ROUTES_LABEL)
		expect(w.text()).toContain(WORKFLOW_EDITED_LABEL)
		const items = w.findAll("[data-test='sh-route']")
		expect(items).toHaveLength(2)
		expect(items[0].find("bdi").text()).toBe(ROUTE_A)
		expect(items[1].find("bdi").text()).toBe(ROUTE_B)
		const edited = w.find("[data-test='sh-edited'] span")
		expect(edited.attributes("title")).toBe("2024-11-24T10:00:00.000Z")
		expect(edited.text()).toBe(view(WORKFLOW).edited?.local)
		expect(w.find("[data-test='sh-routes-none']").exists()).toBe(false)
		expect(w.find("[data-test='sh-routes-more']").exists()).toBe(false)
	})

	it("says none found for [], not recorded for a record without routes, and that more routes were left out", () => {
		expect(target({ ...WORKFLOW, dest_keys: [] }).find("[data-test='sh-routes-none']").text()).toBe(NO_ROUTES_TEXT)
		const { dest_keys: _gone, workflow_edited: _e, ...old } = WORKFLOW
		const w = target(old)
		expect(w.find("[data-test='sh-routes-unrecorded']").text()).toBe(NOT_RECORDED)
		expect(w.find("[data-test='sh-edited']").text()).toBe(NOT_RECORDED)
		expect(w.findAll("[data-test='sh-route']")).toHaveLength(0)
		const more = target({ ...WORKFLOW, dest_keys: [ROUTE_A, DEST_MORE_ROUTES] })
		expect(more.findAll("[data-test='sh-route']")).toHaveLength(1)
		expect(more.find("[data-test='sh-routes-more']").text()).toBe(MORE_ROUTES_TEXT)
	})

	it("shows a text edited stamp as text", () => {
		expect(target({ ...WORKFLOW, workflow_edited: "yesterday" }).find("[data-test='sh-edited']").text()).toBe("yesterday")
	})

	it("shows a route's markup as text and a bidi override as its marker, never cut", () => {
		const route = `argument x → <b>url</b> (step a‮b)`
		const w = target({ ...WORKFLOW, dest_keys: [route] })
		const bdi = w.find("[data-test='sh-route'] bdi")
		expect(bdi.text()).toBe("argument x → <b>url</b> (step a⟨U+202E⟩b)")
		expect(w.find("b").exists()).toBe(false)
		expect(bdi.html()).not.toContain("‮")
	})

	it("is mounted on the card of a queued workflow change", () => {
		const w = mount(NodeCards, {
			props: { nodeId: "s1", result: awaiting(), risk: "change", untrusted: [], prompt: null },
			global: { provide: { [BuilderKey]: ctx() } }
		})
		expect(w.findAll("[data-test='sh-route']")).toHaveLength(2)
	})
})

describe("driftRows: the dest_keys row (SBD-2)", () => {
	it("labels dest_keys as the backend does and lists the now routes", () => {
		const [row] = driftRows({ dest_keys: { queued: "none", now: "argument ip → url (step A); argument host → to (step B)" } })
		expect(row.label).toBe(DEST_LABEL)
		expect(DRIFT_FIELD_LABELS.dest_keys).toBe(DEST_LABEL)
		expect(row.queued).toBe(NO_ROUTES_TEXT)
		expect(row.queuedList).toBeUndefined()
		expect(row.nowList).toEqual(["argument ip → url (step A)", "argument host → to (step B)"])
		expect(row.now).toBe("argument ip → url (step A); argument host → to (step B)")
	})

	it("reads a baseline's null queued value as not recorded, and keeps 'not recorded' as text", () => {
		const [row] = driftRows({ dest_keys: { queued: null, now: "not recorded" } })
		expect(row.queued).toBe(NOT_RECORDED)
		expect(row.now).toBe(NOT_RECORDED)
		expect(row.queuedList).toBeUndefined()
		expect(row.nowList).toBeUndefined()
	})

	it("splits only before a route line's start, and takes an array as a list", () => {
		expect(routeList("argument ip → url (step a; x); the whole argument → body (step b); more routes not shown")).toEqual([
			"argument ip → url (step a; x)",
			"the whole argument → body (step b)",
			"more routes not shown"
		])
		const [row] = driftRows({ dest_keys: { queued: [ROUTE_A], now: [ROUTE_A, ROUTE_B] } })
		expect(row.queuedList).toEqual([ROUTE_A])
		expect(row.nowList).toEqual([ROUTE_A, ROUTE_B])
		expect(row.now).toBe(`${ROUTE_A}; ${ROUTE_B}`)
	})

	it("leaves other rows' shape unchanged", () => {
		expect(driftRows({ workflow_name: { queued: "A", now: "B" } })).toEqual([{ field: "workflow_name", label: "Workflow name", queued: "A", now: "B" }])
	})
})

describe("approvalCard: a dest_keys drift (SBD-2)", () => {
	it("shows the label, never the raw key, and the now routes as a list of bdi items", () => {
		const notice = driftNotice({
			workflow_name: { queued: "Old", now: "Contain host" },
			dest_keys: { queued: "none", now: `${ROUTE_A}; argument host → <i>to</i> (step B)` }
		})
		const w = card(ctx({ approvalNotice: () => notice }))
		const table = w.find("table")
		expect(table.text()).toContain(DEST_LABEL)
		expect(table.findAll("th").some(th => th.text() === "dest_keys")).toBe(false)
		const now = table.findAll("tr").find(tr => tr.text().includes(DEST_LABEL))?.find(".rb-diff-now")
		if (!now) throw new Error("no dest_keys row")
		const items = now.findAll("ul.rb-diff-list li")
		expect(items).toHaveLength(2)
		expect(items[0].find("bdi").text()).toBe(ROUTE_A)
		expect(items[1].find("bdi").text()).toBe("argument host → <i>to</i> (step B)")
		expect(table.find("i:not(.icon-stub)").exists()).toBe(false)
		const nameRow = table.findAll("tr").find(tr => tr.text().includes("Workflow name"))
		expect(nameRow?.find("ul").exists()).toBe(false)
		expect(nameRow?.text()).toContain("Contain host")
	})
})

describe("sBD-2 review: hedged empty routes, a zero stamp, the drift cells", () => {
	it("says on the card that an unreadable or template-code workflow may still send the arguments", () => {
		const text = target({ ...WORKFLOW, dest_keys: [] }).find("[data-test='sh-routes-none']").text()
		expect(text).toContain("too large for CoPilot to read")
		expect(text).toContain("Shuffle template code")
		expect(text).toContain("can still send them")
	})

	it("reads a workflow_edited of 0 or below as not recorded, never the bare number", () => {
		for (const stamp of [0, -5]) {
			const v = view({ ...WORKFLOW, workflow_edited: stamp })
			expect(v.edited).toBeNull()
			expect(v.editedRaw).toBe("")
			expect(target({ ...WORKFLOW, workflow_edited: stamp }).find("[data-test='sh-edited']").text()).toBe(NOT_RECORDED)
		}
	})

	it("shows a pre-SB-2 record's steps beside its unrecorded routes and stamp", () => {
		const { dest_keys: _gone, workflow_edited: _e, ...old } = WORKFLOW
		const w = target(old)
		expect(w.text()).toContain("Block")
		expect(w.text()).toContain("block_ip")
		expect(w.find("[data-test='sh-routes-unrecorded']").text()).toBe(NOT_RECORDED)
		expect(w.find("[data-test='sh-edited']").text()).toBe(NOT_RECORDED)
	})

	it("takes the 'more routes not shown' marker off a drift value and says so under the list", () => {
		const [row] = driftRows({ dest_keys: { queued: [ROUTE_A], now: `${ROUTE_A}; ${ROUTE_B}; ${DEST_MORE_ROUTES}` } })
		expect(row.nowList).toEqual([ROUTE_A, ROUTE_B])
		expect(row.nowMore).toBe(true)
		expect(row.queuedMore).toBeUndefined()
		const [only] = driftRows({ dest_keys: { queued: DEST_MORE_ROUTES, now: [] } })
		expect(only.queued).toBe(MORE_ROUTES_TEXT)
		expect(only.queuedList).toBeUndefined()
		expect(only.now).toBe(NO_ROUTES_TEXT)
	})

	it("renders the queued routes as a list of bdi items, its markup as text, and the marker as a caption", () => {
		const notice = driftNotice({
			dest_keys: { queued: `${ROUTE_A}; argument host → <b>to</b> (step B)`, now: `${ROUTE_B}; ${DEST_MORE_ROUTES}` }
		})
		const w = card(ctx({ approvalNotice: () => notice }))
		const row = w.findAll("tr").find(tr => tr.text().includes(DEST_LABEL))
		if (!row) throw new Error("no dest_keys row")
		const [queuedCell, nowCell] = row.findAll("td")
		const queued = queuedCell.findAll("ul.rb-diff-list li bdi")
		expect(queued.map(b => b.text())).toEqual([ROUTE_A, "argument host → <b>to</b> (step B)"])
		expect(row.find("b").exists()).toBe(false)
		expect(queuedCell.find("[data-test='diff-routes-more']").exists()).toBe(false)
		const now = nowCell.findAll("ul.rb-diff-list li bdi")
		expect(now.map(b => b.text())).toEqual([ROUTE_B])
		expect(nowCell.text()).not.toContain(DEST_MORE_ROUTES)
		expect(nowCell.find("[data-test='diff-routes-more']").text()).toBe(MORE_ROUTES_TEXT)
	})

	it("shows a baseline's queued side as not recorded and an emptied list in the card's hedged words", () => {
		const notice = driftNotice({ dest_keys: { queued: null, now: "none" } })
		const w = card(ctx({ approvalNotice: () => notice }))
		const row = w.findAll("tr").find(tr => tr.text().includes(DEST_LABEL))
		if (!row) throw new Error("no dest_keys row")
		const [queuedCell, nowCell] = row.findAll("td")
		expect(queuedCell.text()).toBe(NOT_RECORDED)
		expect(nowCell.text()).toBe(NO_ROUTES_TEXT)
		expect(row.find("ul").exists()).toBe(false)
	})
})
