/**
 * D24, a sub-playbook block's inner list (SubplaybookInner) over a stub builder context, with the real NodeCards and
 * ApprovalCard: each inner block's full label and nested path, the exit join counted but not listed, an inner
 * change's approval card gated by its own can_decide / can_withdraw, expiry and drift exactly as a top-level one,
 * an inner prompt's answers, untrusted text shown as text, and the folded list a focused row opens.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { PROMPT_TAINT_TITLE } from "../approvalsQueue"
import SubplaybookInner from "../SubplaybookInner.vue"
import { gatherInnerRuns, innerRows, rollupResult } from "../subplaybookRuns"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

const TYPE_LABELS: Record<string, string> = { prompt: "Prompt", velociraptor_quarantine: "Quarantine host", format: "Format", join: "Join" }
const RISK: Record<string, string> = { prompt: "prompt", velociraptor_quarantine: "change", format: "transform", join: "logic" }

function nr(node_id: string, status: PlaybookNodeRun["status"], over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return { node_id, node_type: "format", status, summary: "", ...over }
}

function ctx(runs: PlaybookNodeRun[], over: Record<string, unknown> = {}) {
	const blocks = [{ id: "sp", type: "subplaybook" }]
	const inner = gatherInnerRuns(blocks, runs)
	const entries = inner.get("sp") ?? []
	const block = { id: "sp", data: { def: { type: "subplaybook", label: "Sub-playbook" }, result: rollupResult("sp", entries, { live: false }) } }
	return {
		nodes: ref([block]),
		subplaybookInner: (id: string) => innerRows(inner.get(id) ?? [], { typeLabels: TYPE_LABELS, riskOf: t => RISK[t] ?? null, names: { "sp/fetch": "sp__fetch_host" } }),
		innerFocusId: ref<string | null>(null),
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: (): ApprovalNotice | null => null,
		onApprovalExpired: vi.fn(),
		deciding: ref<Record<string, unknown> | null>(null),
		lastPollAt: ref(Date.now()),
		runStatus: ref(null),
		pollLost: ref(false),
		refreshRun: vi.fn(),
		respondPrompt: vi.fn(),
		...over
	}
}

function render(c: Record<string, unknown>) {
	return mount(SubplaybookInner, { props: { blockId: "sp" }, global: { provide: { [BuilderKey]: c } } })
}
function button(w: ReturnType<typeof render>, text: string) {
	return w.findAll("button").find(b => b.text().trim() === text)
}

function change(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
	return nr("sp/q", "awaiting_approval", {
		node_type: "velociraptor_quarantine",
		approval_expires_in_seconds: 600,
		data: { untrusted_sources: { hostname: { block_id: "sp/fetch" } } },
		...over
	})
}

describe("subplaybookInner list", () => {
	it("lists the inner blocks with full labels and the nested path, never the exit join, and says the join was counted", () => {
		const long = `enrich__${"y".repeat(240)}`
		const w = render(
			ctx([
				nr("sp/a", "ok", { name: long, summary: "done" }),
				nr("sp/inner/b", "ok", { node_type: "prompt" }),
				nr("sp/__exit", "ok", { node_type: "join", name: null })
			])
		)
		expect(w.text()).toContain("Inside this sub-playbook")
		expect(w.text()).toContain("3/3 inner")
		expect(w.text().replace(/\s/g, "")).toContain(long)
		expect(w.text()).toContain("in: inner")
		expect(w.findAll(".rb-inner-row").map(r => r.attributes("data-node-id"))).toEqual(["sp/a", "sp/inner/b"])
		expect(w.text()).toContain("Includes 1 join CoPilot added to merge the sub-playbook's branches")
		expect(w.text()).not.toContain("…")
		expect(w.html()).not.toMatch(/line-clamp|ellipsis/)
	})

	it("renders nothing without inner rows", () => {
		const w = render(ctx([]))
		expect(w.find(".rb-inner").exists()).toBe(false)
	})
})

describe("subplaybookInner approval card (the same card as a top-level block)", () => {
	it("can_decide: Approve & run, Deny and Withdraw act on the inner node id", async () => {
		const c = ctx([change({ can_decide: true, can_withdraw: true })])
		const w = render(c)
		expect(w.text()).toContain("Awaiting approval")
		expect(w.text()).toContain("sp__fetch_host")
		await button(w, "Approve & run")?.trigger("click")
		expect(c.approveNode).toHaveBeenCalledWith("sp/q")
		await button(w, "Deny")?.trigger("click")
		expect(c.denyNode).toHaveBeenCalledWith("sp/q")
		await button(w, "Withdraw")?.trigger("click")
		expect(c.withdrawNode).toHaveBeenCalledWith("sp/q")
	})

	it("without can_decide: no Approve or Deny, and the lock text", () => {
		const w = render(ctx([change({ can_decide: false, can_withdraw: false })]))
		expect(button(w, "Approve & run")).toBeUndefined()
		expect(button(w, "Deny")).toBeUndefined()
		expect(w.text()).toContain("An admin or responder with access to this run's customer and host decides this action.")
	})

	it("shows the expiry countdown", () => {
		const w = render(ctx([change({ can_decide: true })]))
		expect(w.find(".rb-approval-expiry").text()).toBe("expires in 10 min")
	})

	it("a drift on the inner node is approved only through its acknowledgement", async () => {
		const notice: ApprovalNotice = {
			kind: "drift",
			message: "Host changed",
			rows: [{ field: "os", label: "OS", queued: "a", now: "b" }],
			fingerprint: "0123456789abcdef",
			attempt: { runId: "r1", nodeId: "sp/q", selfApprove: false }
		}
		const c = ctx([change({ can_decide: true })], { approvalNotice: (id: string) => (id === "sp/q" ? notice : null) })
		const w = render(c)
		expect(button(w, "Approve & run")).toBeUndefined()
		await button(w, "Acknowledge and approve")?.trigger("click")
		expect(c.acknowledgeDrift).toHaveBeenCalledWith("sp/q")
		expect(c.approveNode).not.toHaveBeenCalled()
	})
})

describe("subplaybookInner prompt card", () => {
	function ask(question = "Contain this host?"): PlaybookNodeRun {
		return nr("sp/ask", "awaiting_prompt", { node_type: "prompt", data: { question, options: ["Quarantine", "Skip"] } })
	}

	it("shows the question and its options; answering calls respondPrompt with the inner id", async () => {
		const c = ctx([ask()])
		const w = render(c)
		expect(w.text()).toContain("Contain this host?")
		await button(w, "Skip")?.trigger("click")
		expect(c.respondPrompt).toHaveBeenCalledWith("sp/ask", "Skip")
	})

	it("every option is disabled while a decision is in flight", () => {
		const w = render(ctx([ask()], { deciding: ref({ nodeId: "other", kind: "approve" }) }))
		const opts = w.findAll(".rb-prompt-actions button")
		expect(opts.length).toBe(2)
		for (const b of opts) expect(b.attributes("disabled")).toBeDefined()
	})

	it("untrusted text renders as text, with hidden characters marked", () => {
		const w = render(ctx([ask("<img src=x onerror=alert(1)> evil‮txt"), nr("sp/<img src=y onerror=1>", "ok", { name: "<img src=z>" })]))
		expect(w.find("img").exists()).toBe(false)
		expect(w.text()).toContain("<img src=x onerror=alert(1)>")
		expect(w.text()).toContain("⟨U+202E⟩")
		expect(w.text()).not.toContain("‮")
	})
})

describe("subplaybookInner disclosure and focus", () => {
	const many = Array.from({ length: 10 }, (_, i) => nr(`sp/n${i}`, "ok", { summary: `row ${i}` }))

	it("a long list starts folded and toggles", async () => {
		const w = render(ctx(many))
		const toggle = w.find(".rb-inner-toggle")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(toggle.text()).toContain("Show the 10 other inner blocks")
		expect(w.findAll(".rb-inner-row").length).toBe(0)
		await toggle.trigger("click")
		expect(w.find(".rb-inner-toggle").attributes("aria-expanded")).toBe("true")
		expect(w.findAll(".rb-inner-row").length).toBe(10)
		expect(w.find(".rb-inner-toggle").text()).toContain("Hide the 10 other inner blocks")
	})

	it("a short list starts open", () => {
		const w = render(ctx(many.filter((_, i) => i < 3)))
		expect(w.find(".rb-inner-toggle").attributes("aria-expanded")).toBe("true")
		expect(w.findAll(".rb-inner-row").length).toBe(3)
	})

	it("a focused hidden row opens the list and is marked current", async () => {
		const focus = ref<string | null>(null)
		const w = render(ctx(many, { innerFocusId: focus }))
		expect(w.findAll(".rb-inner-row").length).toBe(0)
		focus.value = "sp/n7"
		await nextTick()
		await nextTick()
		const row = w.find('[data-node-id="sp/n7"]')
		expect(row.exists()).toBe(true)
		expect(row.attributes("aria-current")).toBe("true")
		expect(row.classes()).toContain("is-focused")
	})
})

describe("subplaybookInner: what an inner Approve runs (review fixes)", () => {
	function command(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
		return change({
			node_type: "velociraptor_quarantine",
			name: "Enrich IP__check reputation",
			can_decide: true,
			data: {
				untrusted_sources: { hostname: { block_id: "sp/fetch" } },
				pending_inputs: { hostname: "dc01", action: "quarantine", note: `line one\nline two ${"w".repeat(200)}` }
			},
			...over
		})
	}

	it("shows the recorded inputs, every key and value whole, in the card's Details under the actions", async () => {
		const w = render(ctx([command()]))
		expect(w.text()).toContain("Inputs as launched: what Approve runs")
		const launched = w.find(".rb-launched")
		expect(launched.text()).toContain("hostname")
		expect(launched.text()).toContain("dc01")
		expect(launched.text()).toContain("quarantine")
		expect(launched.text().replace(/\s/g, "")).toContain(`linetwo${"w".repeat(200)}`)
		// the card's Details hold them, in the card, after the actions; closed until opened (a wide card shows them anyway)
		const details = w.find(".rb-approval .rb-approval-details")
		expect(details.find(".rb-launched").exists()).toBe(true)
		const html = w.html()
		expect(html.indexOf("Approve &amp; run")).toBeLessThan(html.indexOf("rb-launched"))
		const toggle = details.find("[data-test=approval-details-toggle]")
		expect(toggle.text()).toBe("Details")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(toggle.attributes("aria-controls")).toBe(details.find(".rb-approval-details-body").attributes("id"))
		expect(details.classes()).not.toContain("is-open")
		await toggle.trigger("click")
		expect(toggle.attributes("aria-expanded")).toBe("true")
		expect(details.classes()).toContain("is-open")
		expect(w.text()).not.toContain("…")
	})

	it("an approved change running keeps showing what it runs, untitled as Approve", () => {
		const w = render(ctx([command({ status: "running", decided_by: "ana", can_decide: false })]))
		expect(w.find(".rb-launched").text()).toContain("Inputs as launched")
		expect(w.text()).not.toContain("what Approve runs")
		expect(w.find(".rb-launched").text()).toContain("dc01")
	})

	it("a recorded value is text, never markup, with hidden characters marked", () => {
		const w = render(ctx([command({ data: { pending_inputs: { hostname: "<img src=x onerror=1>\u202E", action: "quarantine" } } })]))
		expect(w.find(".rb-launched img").exists()).toBe(false)
		expect(w.find(".rb-launched").text()).toContain("<img src=x onerror=1>")
		expect(w.find(".rb-launched").text()).not.toContain("\u202E")
		expect(w.find(".rb-launched").text()).toContain("⟨U+202E⟩")
	})

	it("a named inner change shows its type and action beside the name, the outer prefix dropped", () => {
		const runs = [command()]
		const inner = gatherInnerRuns([{ id: "sp", type: "subplaybook" }], runs)
		const w = render(
			ctx(runs, {
				subplaybookInner: () => innerRows(inner.get("sp") ?? [], { typeLabels: TYPE_LABELS, riskOf: t => RISK[t] ?? null, names: {}, outerNames: ["Enrich IP", "sp"] })
			})
		)
		expect(w.find('[data-node-id="sp/q"] .rb-inner-label').text()).toBe("check reputation")
		const line = w.find('[data-node-id="sp/q"] .rb-inner-line')
		expect(line.find(".rb-inner-type").text()).toBe("Quarantine host")
		expect(line.find(".rb-inner-ident").text()).toBe("quarantine")
	})
})

describe("subplaybookInner: deferred and failed rows (review fixes)", () => {
	it("a skip behind an open prompt reads Waiting, never Skipped", () => {
		const runs = [
			nr("sp/ask", "awaiting_prompt", { node_type: "prompt", data: { question: "Go?", options: ["Yes"] } }),
			nr("sp/after", "skipped", { summary: "Skipped — an upstream condition was not met" })
		]
		const graph = { nodes: runs.map(r => ({ id: r.node_id, type: r.node_type, inputs: {} })), edges: [{ source: "sp/ask", target: "sp/after" }] }
		const inner = gatherInnerRuns([{ id: "sp", type: "subplaybook" }], runs, { graph })
		const w = render(ctx(runs, { subplaybookInner: () => innerRows(inner.get("sp") ?? [], { typeLabels: TYPE_LABELS, riskOf: t => RISK[t] ?? null, names: {} }) }))
		const row = w.find('[data-node-id="sp/after"]')
		expect(row.find(".rb-inner-status").text()).toBe("Waiting")
		expect(row.text()).not.toContain("Skipped")
	})

	it("a failure and an expired change stay above the fold in a long list", () => {
		const many = Array.from({ length: 10 }, (_, i) => nr(`sp/n${i}`, "ok"))
		const w = render(
			ctx([...many, nr("sp/bad", "error", { error: "lookup failed" }), nr("sp/q", "expired", { node_type: "velociraptor_quarantine" })])
		)
		expect(w.find(".rb-inner-toggle").attributes("aria-expanded")).toBe("false")
		expect(w.findAll(".rb-inner-row").map(r => r.attributes("data-node-id"))).toEqual(["sp/bad", "sp/q"])
		expect(w.find('[data-node-id="sp/bad"] .rb-inner-detail').text()).toBe("lookup failed")
	})
})

// SB-3D: an inner Shuffle error the server offers to check carries its card and still says what failed.
describe("subplaybookInner: Check in Shuffle (SB-3D)", () => {
	const SHUFFLE = { "sp/sh": "shuffle_action_write" }
	function shuffleCtx(run: PlaybookNodeRun, over: Record<string, unknown> = {}, noted: string[] = []) {
		return ctx([run], {
			subplaybookInner: (id: string) =>
				innerRows(gatherInnerRuns([{ id: "sp", type: "subplaybook" }], [run]).get(id) ?? [], {
					typeLabels: TYPE_LABELS,
					riskOf: t => (t === SHUFFLE["sp/sh"] ? "write" : (RISK[t] ?? null)),
					names: {},
					hasCheckNote: id2 => noted.includes(id2)
				}),
			checkShuffle: vi.fn(),
			...over
		})
	}

	it("shows the card with the check and the row's own error text", () => {
		const run = nr("sp/sh", "error", {
			node_type: SHUFFLE["sp/sh"],
			error: "Shuffle didn't answer in 300s",
			can_check_shuffle: true,
			data: { may_have_run: true, timed_out: true, timeout_seconds: 300 }
		})
		const w = render(shuffleCtx(run))
		const row = w.find("[data-node-id='sp/sh']")
		expect(row.find(".rb-recovery").exists()).toBe(true)
		expect(row.findAll("button").some(b => b.text().includes("Check in Shuffle"))).toBe(true)
		expect(row.find(".rb-inner-detail").text()).toBe("Shuffle didn't answer in 300s")
		expect(row.find(".rb-inner-detail").classes()).toContain("is-error")
	})

	it("keeps the card and the check's answer once the server stops offering the check", () => {
		const run = nr("sp/sh", "error", { node_type: SHUFFLE["sp/sh"], error: "failed", can_check_shuffle: false, data: { may_have_run: true } })
		const text = "Shuffle's run ended with only some of it done; check in Shuffle what it did"
		const note = { runId: "r1", status: "error", attempt: 0, error: "failed", settled: false, text, tone: "info" }
		const w = render(shuffleCtx(run, { shuffleCheckNote: (id: string) => (id === "sp/sh" ? note : null) }, ["sp/sh"]))
		const row = w.find("[data-node-id='sp/sh']")
		expect(row.find(".rb-recovery").exists()).toBe(true)
		expect(row.findAll("button").some(b => b.text().includes("Check in Shuffle"))).toBe(false)
		expect(row.find(".rb-recovery-check").text()).toBe(text)
		expect(row.find(".rb-inner-detail").text()).toBe("failed")
	})
})

describe("subplaybookInner prompt card: the question's fetched data (RB-39D)", () => {
	function ask(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
		return nr("sp/ask", "awaiting_prompt", { node_type: "prompt", data: { question: "Isolate?", options: ["Yes"] }, ...over })
	}

	it("an inner prompt whose question carries fetched data shows the queue's note on its card", () => {
		const w = render(ctx([ask({ untrusted_inputs: { question: { block_id: "sp/fetch", block_name: "sp__fetch_host", block_type: "agent_info" } } })]))
		const note = w.find('[data-node-id="sp/ask"] [data-test=untrusted-note]')
		expect(note.exists()).toBe(true)
		expect(note.text()).toContain(PROMPT_TAINT_TITLE)
		expect(note.text()).toContain("sp__fetch_host")
	})

	it("the same inner prompt without the field has no note", () => {
		const w = render(ctx([ask()]))
		expect(w.find('[data-node-id="sp/ask"] .rb-prompt').exists()).toBe(true)
		expect(w.find('[data-node-id="sp/ask"] [data-test=untrusted-note]').exists()).toBe(false)
	})
})
