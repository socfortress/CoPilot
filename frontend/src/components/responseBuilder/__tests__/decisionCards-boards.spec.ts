/**
 * The decision cards and the Approvals panel as the "Variante A · Console" boards draw them (A5, A5b, A6):
 * - a block's decision card: its first line (the block's name, the time left), one line of what is waited for, the
 *   small actions, and what the old card showed above them behind Details;
 * - the approvals queue's item: the gate drawn flat inside the item's own card (header through the gate's `head`
 *   slot with the countdown, the record in view above the actions, Open run beside them);
 * - the panel: title row with Refresh and the editor's close button, the tabs with their counts, the closing line;
 * - a decision's button: its loading state.
 */
import type { PlaybookApprovalItem, PlaybookNodeRun } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, provide, ref } from "vue"
import { useApprovalsQueue } from "@/views/responseBuilder/useApprovalsQueue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import ApprovalCard from "../ApprovalCard.vue"
import ApprovalsQueue from "../ApprovalsQueue.vue"
import DecisionButton from "../DecisionButton.vue"
import NodeCards from "../NodeCards.vue"
import RecoveryCard from "../RecoveryCard.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const api = vi.hoisted(() => ({ listApprovals: vi.fn(), approveNode: vi.fn(), denyNode: vi.fn(), withdrawNode: vi.fn() }))
vi.mock("@/api", () => ({ default: { playbooks: api } }))

const NOW = Date.parse("2026-12-22T10:00:00Z")

function awaiting(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return {
		node_id: "q1",
		node_type: "velociraptor_quarantine",
		status: "awaiting_approval",
		summary: "",
		can_decide: true,
		approval_expires_in_seconds: 600,
		data: { pending_inputs: { hostname: "dc01", action: "quarantine" } },
		...over
	}
}

function ctx(over: Record<string, unknown> = {}) {
	return {
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: () => null,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		lastPollAt: ref(Date.now()),
		runStatus: ref(null),
		respondPrompt: vi.fn(),
		...over
	}
}

afterEach(() => {
	vi.useRealTimers()
	document.body.innerHTML = ""
})

describe("a block's approval card (board A5)", () => {
	it("names the block in its first line, with the countdown; the lock says the state in words", () => {
		const w = mount(ApprovalCard, {
			props: { nodeId: "q1", result: awaiting(), risk: "change", untrusted: [], label: "Quarantine <b>host</b>" },
			global: { provide: { [BuilderKey]: ctx() } }
		})
		const head = w.find(".rb-approval-head")
		// the name is text, never markup
		expect(head.find("b").exists()).toBe(false)
		expect(head.find(".rb-approval-title").text()).toBe("Quarantine <b>host</b>")
		expect(head.find(".rb-approval-glyph").attributes("aria-label")).toBe("Awaiting approval")
		expect(head.find(".rb-approval-glyph [data-icon='carbon:locked']").exists()).toBe(true)
		expect(head.find(".rb-approval-expiry").text()).toBe("expires in 10 min")
		// one line of what approving does, then the small actions
		expect(w.find(".rb-approval-hint").text()).toBe("On dc01. This changes the endpoint. Approving runs it as you.")
		const buttons = w.findAll(".rb-approval-actions button")
		expect(buttons.map(b => b.text())).toEqual(["Approve & run", "Deny"])
		for (const b of buttons) expect(b.classes()).toContain("rbc-btn--s")
		expect(buttons[0].classes()).toContain("rbc-btn--errf")
		expect(buttons[1].classes()).toContain("rbc-btn--ter")
	})

	it("without a name the first line reads the state", () => {
		const w = mount(ApprovalCard, { props: { nodeId: "q1", result: awaiting(), risk: "change", untrusted: [] }, global: { provide: { [BuilderKey]: ctx() } } })
		expect(w.find(".rb-approval-title").text()).toBe("Awaiting approval")
	})

	it("keeps what Approve runs behind Details, under the actions, closed until opened", async () => {
		const w = mount(NodeCards, {
			props: { nodeId: "q1", result: awaiting(), risk: "change", untrusted: [], prompt: null, label: "Quarantine host" },
			global: { provide: { [BuilderKey]: ctx() } }
		})
		const details = w.find(".rb-approval-after .rb-approval-details")
		expect(details.find(".rb-launched").text()).toContain("dc01")
		const toggle = details.find("[data-test=approval-details-toggle]")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		await toggle.trigger("click")
		expect(toggle.attributes("aria-expanded")).toBe("true")
		expect(details.classes()).toContain("is-open")
		// the toggle is no decision: the actions hold only the decisions
		expect(w.findAll(".rb-approval-actions button").map(b => b.text())).toEqual(["Approve & run", "Deny"])
	})

	it("says a quarantine's reason apart from what Approve runs, as text, and says so when none was given", () => {
		const card = (data: Record<string, unknown>, node_type = "velociraptor_quarantine") =>
			mount(NodeCards, {
				props: { nodeId: "q1", result: awaiting({ node_type, data: { pending_inputs: data } }), risk: "change", untrusted: [], prompt: null },
				global: { provide: { [BuilderKey]: ctx() } }
			})
		const w = card({ hostname: "dc01", action: "quarantine", reason: "Confirmed <b>by hand</b>\u202E" })
		expect(w.find("[data-test=approval-reason]").text()).toBe("ReasonConfirmed <b>by hand</b>⟨U+202E⟩")
		expect(w.findAll(".rb-launched-list dt").map(d => d.text())).toEqual(["hostname", "action"])
		expect(card({ hostname: "dc01", action: "quarantine" }).find("[data-test=approval-reason]").text()).toBe("ReasonNone given.")
		expect(card({ hostname: "dc01", command: "whoami" }, "velociraptor_command").find("[data-test=approval-reason]").exists()).toBe(false)
	})

	it("offers no Details when the run recorded nothing to show", () => {
		const w = mount(NodeCards, {
			props: { nodeId: "q1", result: awaiting({ data: {} }), risk: "change", untrusted: [], prompt: null },
			global: { provide: { [BuilderKey]: ctx() } }
		})
		expect(w.find("[data-test=approval-details-toggle]").exists()).toBe(false)
	})

	it("fetched inputs stay in view, before the actions, never behind Details", () => {
		const w = mount(ApprovalCard, {
			props: { nodeId: "q1", result: awaiting(), risk: "change", untrusted: [{ input: "hostname", source: "host_details_1", blockType: "" }] },
			global: { provide: { [BuilderKey]: ctx() } }
		})
		const html = w.html()
		expect(w.find(".rb-approval-warn .rb-approval-taint").text()).toContain("host_details_1")
		expect(html.indexOf("rb-approval-taint")).toBeLessThan(html.indexOf("rb-approval-actions"))
		expect(w.find(".rb-approval-details .rb-approval-taint").exists()).toBe(false)
	})

	it("names the recorded host in its line; a Shuffle change and a record without one name none", () => {
		const line = (over: Partial<PlaybookNodeRun>) => {
			const w = mount(NodeCards, {
				props: { nodeId: "q1", result: awaiting(over), risk: "change", untrusted: [], prompt: null, label: "quarantine_host_1" },
				global: { provide: { [BuilderKey]: ctx() } }
			})
			const host = w.find("[data-test=approval-host]")
			return { host: host.exists() ? host.text() : null, hint: w.find(".rb-approval-hint").text() }
		}
		const named = line({ data: { pending_inputs: { hostname: "dc01\u202E", action: "quarantine" } } })
		// untrusted: as text, a hidden character shown
		expect(named.host).toBe("dc01⟨U+202E⟩")
		expect(named.hint).toMatch(/^On dc01⟨U\+202E⟩\. /)
		expect(line({ data: { pending_inputs: { action: "quarantine" } } }).host).toBeNull()
		expect(line({ node_type: "shuffle_action_change", data: { pending_inputs: { hostname: "dc01" } } }).host).toBeNull()
	})

	it("a running block that needed no approval still shows what its record carries", () => {
		const running = awaiting({ status: "running", decided_by: null })
		const w = mount(NodeCards, { props: { nodeId: "q1", result: running, risk: "read", untrusted: [], prompt: null }, global: { provide: { [BuilderKey]: ctx() } } })
		expect(w.find(".rb-approval").exists()).toBe(false)
		expect(w.find(".rb-launched").text()).toContain("Inputs as launched")
	})
})

describe("a block's prompt card (board A5)", () => {
	function prompt(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
		return {
			node_id: "p1",
			node_type: "prompt",
			status: "awaiting_prompt",
			summary: "",
			awaiting_since: new Date(NOW - 3 * 3_600_000).toISOString(),
			prompt_expires_in_seconds: 3600,
			prompt_expires_at: new Date(NOW + 3_600_000).toISOString(),
			received_at: NOW,
			...over
		}
	}

	it("names the block and the time left in its first line, the question in the text line, the answers as small buttons", async () => {
		vi.useFakeTimers()
		vi.setSystemTime(NOW)
		const c = ctx({ runStatus: ref({ status: "awaiting_approval" }) })
		const w = mount(NodeCards, {
			props: { nodeId: "p1", result: prompt(), risk: "prompt", untrusted: [], prompt: { question: "Isolate it?", options: ["Yes", "No"] }, label: "Ask the analyst" },
			global: { provide: { [BuilderKey]: c } }
		})
		expect(w.find(".rb-prompt-head .rb-prompt-title").text()).toBe("Ask the analyst")
		expect(w.find(".rb-prompt-head .rb-prompt-glyph").attributes("aria-label")).toBe("Waiting for an answer")
		expect(w.find(".rb-prompt-head [data-test=prompt-expires]").text()).toBe("expires in 1 h")
		expect(w.find(".rb-prompt-question").text()).toBe("Isolate it?")
		const answers = w.findAll(".rb-prompt-actions button")
		expect(answers.map(b => b.text())).toEqual(["Yes", "No"])
		for (const b of answers) expect(b.classes()).toContain("rbc-btn--s")
		await answers[0].trigger("click")
		expect(c.respondPrompt).toHaveBeenCalledWith("p1", "Yes")
		// when it began waiting sits behind Details
		const details = w.find(".rb-prompt-details")
		expect(details.find("[data-test=prompt-since]").text()).toContain("waiting 3 h")
		const toggle = details.find("[data-test=prompt-details-toggle]")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		await toggle.trigger("click")
		expect(details.classes()).toContain("is-open")
		w.unmount()
	})
})

describe("a block's recovery card", () => {
	it("names the block before what happened, and offers its choices as small buttons", () => {
		const row = { node_id: "c1", node_type: "velociraptor_collect", status: "interrupted", summary: "", can_settle: true, settle_outcomes: ["rerun", "skip"] } as PlaybookNodeRun
		const w = mount(RecoveryCard, {
			props: { nodeId: "c1", result: row, risk: "read", label: "collect_1" },
			global: { provide: { [BuilderKey]: { deciding: ref(null), runStatus: ref({ status: "interrupted" }) } } }
		})
		expect(w.find(".rb-recovery-title").text()).toBe("collect_1 · Interrupted before it finished")
		const buttons = w.findAll(".rb-recovery-actions button")
		expect(buttons.map(b => b.text())).toEqual(["Re-run", "Skip"])
		for (const b of buttons) expect(b.classes()).toContain("rbc-btn--s")
		// what the choices do stays, under the actions
		expect(w.find(".rb-recovery-after").text()).toContain("Re-run reads again")
	})
})

describe("the strip of a step in the expanded run (board A5b)", () => {
	it("doesn't repeat the name and expiry its row says, and keeps an ended run's state and a recovery's headline", () => {
		const css = readFileSync(resolve(__dirname, "../BlockDecisions.vue"), "utf8")
		const strip = css.slice(css.indexOf(".rb-runx-decisions > .rb-decisions {"))
		const hidden = strip.slice(strip.indexOf("> .rb-approval .rb-approval-head"), strip.indexOf("display: none"))
		expect(hidden).toContain(".rb-approval-head:not(.is-ended)")
		expect(hidden).toContain(".rb-prompt-head")
		expect(hidden).toContain(".rb-recovery-name")
		expect(hidden).not.toContain(".rb-recovery-head")
		const ended = mount(NodeCards, {
			props: { nodeId: "q1", result: awaiting(), risk: "change", untrusted: [], prompt: null, label: "quarantine_host_1" },
			global: { provide: { [BuilderKey]: ctx({ runStatus: ref({ status: "cancelled" }) }) } }
		})
		expect(ended.find(".rb-approval-head").classes()).toContain("is-ended")
	})
})

describe("a decision's button", () => {
	it("is a native Console button; while loading it says so, turns its glyph and takes no click", async () => {
		const onClick = vi.fn()
		const w = mount(DecisionButton, { props: { tone: "errf", small: true, icon: "carbon:checkmark", onClick }, slots: { default: "Approve" } })
		const b = w.find("button")
		expect(b.attributes("type")).toBe("button")
		expect(b.classes()).toEqual(expect.arrayContaining(["rbc-btn", "rbc-btn--errf", "rbc-btn--s"]))
		expect(b.find("[data-icon='carbon:checkmark']").exists()).toBe(true)
		await b.trigger("click")
		expect(onClick).toHaveBeenCalledTimes(1)
		await w.setProps({ loading: true })
		expect(b.attributes("aria-busy")).toBe("true")
		expect(b.attributes("aria-disabled")).toBe("true")
		// still focusable: never `disabled` for its own request
		expect(b.attributes("disabled")).toBeUndefined()
		expect(b.find("[data-icon='carbon:circle-dash']").exists()).toBe(true)
		expect(b.find("[data-icon='carbon:checkmark']").exists()).toBe(false)
		await b.trigger("click")
		expect(onClick).toHaveBeenCalledTimes(1)
	})

	it("disabled takes no click either", async () => {
		const onClick = vi.fn()
		const w = mount(DecisionButton, { props: { disabled: true, onClick }, slots: { default: "Deny" } })
		expect(w.find("button").attributes("disabled")).toBeDefined()
		await w.find("button").trigger("click")
		expect(onClick).not.toHaveBeenCalled()
	})
})

function item(over: Partial<PlaybookApprovalItem> = {}): PlaybookApprovalItem {
	return {
		run_id: "run_7e6a",
		node_id: "q1",
		node_type: "velociraptor_quarantine",
		node_name: "quarantine_host_1",
		playbook_name: "Contain host",
		alert_id: 42,
		customer_code: "acme",
		requested_by: "ana",
		self_requested: false,
		simulated: true,
		awaiting_since: "2026-12-22T09:00:00Z",
		expires_in_seconds: 1500,
		approval_expires_at: null,
		pending_inputs: { hostname: "dc01", action: "quarantine" },
		untrusted_inputs: null,
		target_snapshot: { hostname: "dc01", customer_code: "acme", os: "Windows", critical_asset: false },
		can_decide: true,
		can_withdraw: false,
		...over
	}
}

function answer(items: PlaybookApprovalItem[], more: Record<string, unknown> = {}) {
	return { data: { success: true, message: "", approvals: items, empty_reason: null, ...more } }
}

function renderQueue(slots: Record<string, () => unknown> = {}) {
	const openRun = vi.fn()
	const Host = defineComponent({
		setup() {
			const typeLabels = ref({ velociraptor_quarantine: "Quarantine host" })
			const approvalsQueue = useApprovalsQueue({
				message: { success: vi.fn(), info: vi.fn(), error: vi.fn() },
				dialog: { warning: vi.fn() },
				typeLabels,
				viewShown: ref(true),
				openRunId: ref(null),
				refreshOpenRun: vi.fn(),
				askCritical: vi.fn()
			})
			provide(BuilderKey as symbol, { approvalsQueue, typeLabels, openRun, deciding: ref(null), respondPrompt: vi.fn() })
			return () => h(ApprovalsQueue, null, slots)
		}
	})
	return { w: mount(Host, { attachTo: document.body }), openRun }
}

describe("the Approvals panel (board A6)", () => {
	beforeEach(() => {
		for (const f of Object.values(api)) f.mockReset()
		api.listApprovals.mockImplementation((scope: string) =>
			Promise.resolve(scope === "mine" ? answer([item({ node_id: "m1", self_requested: true }), item({ node_id: "m2", self_requested: true })]) : answer([item()]))
		)
	})

	it("heads the panel with its title, Refresh and the editor's close button, then the two tabs with their counts", async () => {
		const { w } = renderQueue({ close: () => h("button", { "class": "close-stub", "aria-label": "Close approvals" }) })
		await flushPromises()
		const head = w.find(".rb-queue-head")
		expect(head.classes()).toContain("rbc-hd")
		expect(head.find("[data-icon='carbon:checkmark-outline']").exists()).toBe(true)
		expect(head.find("h2#rb-queue-title").text()).toBe("Approvals")
		const refresh = head.find("[data-test=queue-refresh]")
		expect(refresh.text()).toBe("Refresh")
		expect(refresh.classes()).toEqual(expect.arrayContaining(["rbc-btn--q", "rbc-btn--s"]))
		// when the list was last read: Refresh's tooltip, and the line that closes the panel
		expect(refresh.attributes("title")).toMatch(/^Updated /)
		expect(w.find(".rb-queue-updated").text()).toMatch(/^Updated /)
		// the close button comes after Refresh, in the title row
		const order = head.findAll("button").map(b => b.attributes("data-test") ?? b.attributes("class"))
		expect(order).toEqual(["queue-refresh", "close-stub"])

		const tabs = w.findAll(".rb-queue-tabs [role=tab]")
		expect(tabs.map(t => t.classes().includes("rbc-tab"))).toEqual([true, true])
		expect(tabs[0].find("[data-test=queue-badge]").classes()).toContain("rbc-cnt")
		expect(tabs[0].find("[data-test=queue-badge]").text()).toBe("1")
		// "I requested" is counted once its list was read
		expect(tabs[1].find("[data-test=queue-mine-count]").exists()).toBe(false)
		await tabs[1].trigger("click")
		await flushPromises()
		const mine = w.find("[data-test=queue-tab-mine] [data-test=queue-mine-count]")
		expect(mine.text()).toBe("2")
		expect(mine.classes()).toContain("rbc-cnt--n")
		w.unmount()
	})

	it("a truncated 'I requested' list counts N+", async () => {
		api.listApprovals.mockImplementation((scope: string) => Promise.resolve(scope === "mine" ? answer([item({ node_id: "m1" })], { truncated: true }) : answer([])))
		const { w } = renderQueue()
		await flushPromises()
		await w.find("[data-test=queue-tab-mine]").trigger("click")
		await flushPromises()
		expect(w.find("[data-test=queue-mine-count]").text()).toBe("1+")
		// a truncated list is not whole: no closing line
		expect(w.find("[data-test=queue-end]").exists()).toBe(false)
		w.unmount()
	})

	it("closes a whole list with one line, and says what the panel is at its end", async () => {
		const { w } = renderQueue()
		await flushPromises()
		expect(w.find("[data-test=queue-end]").text()).toBe("Nothing else is waiting for you.")
		expect(w.find(".rb-queue-foot .rb-queue-lede").text()).toContain("Approving or answering continues the run as you")
		await w.find("[data-test=queue-tab-mine]").trigger("click")
		await flushPromises()
		expect(w.find("[data-test=queue-end]").text()).toBe("Nothing else you requested is waiting.")
		w.unmount()
	})

	it("an empty list has its own line and no closing one", async () => {
		api.listApprovals.mockResolvedValue(answer([]))
		const { w } = renderQueue()
		await flushPromises()
		expect(w.find("[data-test=queue-empty]").text()).toBe("Nothing is waiting for your decision.")
		expect(w.find("[data-test=queue-end]").exists()).toBe(false)
		w.unmount()
	})

	it("an item is one card: tile, label, action and host, the countdown as a tag; the record; the target; the actions with Open run", async () => {
		const { w, openRun } = renderQueue()
		await flushPromises()
		const card = w.find("[data-test=queue-item-q1]")
		expect(card.classes()).toEqual(expect.arrayContaining(["rbc-card", "rb-qi"]))
		// the gate is drawn flat: the item is the card
		expect(card.find(".rb-approval").classes()).toContain("rb-approval--flat")
		const head = card.find(".rb-qi-head")
		expect(head.find(".rbc-tile.rbc-cat-change [data-icon='carbon:locked']").exists()).toBe(true)
		expect(head.find(".rbc-lb").text()).toBe("Approval")
		expect(head.find(".rb-qi-action").text()).toBe("Quarantine host · dc01")
		const expiry = head.find(".rb-approval-expiry")
		expect(expiry.text()).toBe("expires in 25 min")
		expect(expiry.classes()).toEqual(expect.arrayContaining(["rbc-tag", "rbc-tag--warn"]))
		expect(expiry.find("[data-icon='carbon:time']").exists()).toBe(true)
		// the record, as label / value rows
		const rows = Object.fromEntries(card.findAll(".rb-qi-head ~ .rb-qi-meta > div").map(r => [r.find("dt").text(), r.find("dd").text()]))
		expect(rows).toMatchObject({ "Playbook": "Contain host", "Block": "quarantine_host_1", "Alert": "#42", "Customer": "acme", "Requested by": "ana", "Run": "run_7e6a" })
		expect(rows["Waiting since"]).toBeTruthy()
		// the target as recorded, in a filled field
		const target = card.find("[data-test=queue-host]")
		expect(target.find(".rbc-lb").text()).toBe("Target, as recorded")
		expect(target.find(".rbc-inp .rbc-mono").text()).toBe("dc01")
		// what Approve runs stays in view, above the actions
		const html = card.html()
		expect(card.find(".rb-approval-record .rb-launched").text()).toContain("quarantine")
		expect(card.find("[data-test=approval-details-toggle]").exists()).toBe(false)
		expect(html.indexOf("rb-launched")).toBeLessThan(html.indexOf("rb-approval-actions"))
		// full-size actions, Open run last
		const buttons = card.findAll(".rb-approval-actions button")
		expect(buttons.map(b => b.text())).toEqual(["Approve & run", "Deny", "Open run"])
		for (const b of buttons) expect(b.classes()).not.toContain("rbc-btn--s")
		expect(buttons[2].classes()).toContain("rbc-btn--q")
		await buttons[2].trigger("click")
		expect(openRun).toHaveBeenCalledWith("run_7e6a")
		// a simulated run says so
		expect(card.find(".rb-qi-tags").text()).toContain("Simulated run")
		w.unmount()
	})

	it("a prompt says how long it has left as a tag, from what the server lists; past its window it says that instead", async () => {
		const p = {
			kind: "prompt",
run_id: "run_p",
node_id: "ask",
node_type: "prompt",
node_name: "Ask",
playbook_name: "Contain host",
alert_id: 42,
customer_code: "acme",
			requested_by: "ana",
self_requested: false,
simulated: false,
awaiting_since: "2026-12-22T09:00:00Z",
question: "Isolate it?",
options: ["Yes"],
			untrusted_inputs: null,
can_answer: true,
needs_resume: false,
mode_changed: null
		}
		api.listApprovals.mockResolvedValue(
			answer([], {
				prompts: [
					{ ...p, expires_at: null, expires_in_seconds: 7200, past_window: false },
					{ ...p, run_id: "run_old", expires_at: null, expires_in_seconds: 0, past_window: true, needs_resume: true, can_answer: false }
				]
			})
		)
		const { w } = renderQueue()
		await flushPromises()
		const [open, past] = w.findAll(".rb-qp")
		const tag = open.find(".rb-qp-head [data-test=prompt-expires]")
		expect(tag.text()).toBe("expires in 2 h")
		expect(tag.classes()).toEqual(expect.arrayContaining(["rbc-tag", "rbc-tag--warn"]))
		expect(past.find("[data-test=prompt-expires]").exists()).toBe(false)
		expect(past.find("[data-test=prompt-past-window]").exists()).toBe(true)
		w.unmount()
	})

	it("an item whose record names no host is titled by its action alone", async () => {
		api.listApprovals.mockResolvedValue(answer([item({ pending_inputs: { action: "quarantine" }, target_snapshot: null })]))
		const { w } = renderQueue()
		await flushPromises()
		expect(w.find("[data-test=queue-item-q1] .rb-qi-action").text()).toBe("Quarantine host")
		expect(w.find("[data-test=queue-host]").exists()).toBe(false)
		w.unmount()
	})
})
