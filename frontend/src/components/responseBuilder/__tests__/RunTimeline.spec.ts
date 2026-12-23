/**
 * RunTimeline (D26): a simulated run says so in the timeline's head, and a block whose own action was faked
 * (`data.simulated`) says so on its row; a live run shows neither.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import RunTimeline from "../RunTimeline.vue"

vi.mock("../Breakable.vue", () => ({
	default: defineComponent({ name: "Breakable", props: { text: [String, Number], mono: Boolean }, setup: p => () => h("span", { class: "brk" }, String(p.text)) })
}))

const NODES: PlaybookNodeRun[] = [
	{ node_id: "a", node_type: "agent_info", status: "ok", summary: "host found", started_at: "2026-11-23T10:00:01Z", finished_at: "2026-11-23T10:00:02Z" },
	{
		node_id: "q",
		node_type: "velociraptor_quarantine",
		status: "ok",
		summary: "quarantined (simulated)",
		data: { simulated: true },
		started_at: "2026-11-23T10:00:03Z",
		finished_at: "2026-11-23T10:00:04Z"
	}
]

describe("runTimeline simulated badge (D26)", () => {
	it("a simulated run carries the badge in its head and on the faked block's row", () => {
		const w = mount(RunTimeline, { props: { nodes: NODES, simulated: true } })
		expect(w.find(".rb-timeline-head .rb-tl-sim").text()).toBe("Simulated")
		const rows = w.findAll(".rb-tl-row")
		const faked = rows.find(r => r.text().includes("quarantined (simulated)"))
		const real = rows.find(r => r.text().includes("host found"))
		expect(faked?.find(".rb-tl-sim").exists()).toBe(true)
		expect(real?.find(".rb-tl-sim").exists()).toBe(false)
	})

	it("a live run shows no 'Simulated' anywhere", () => {
		const live = NODES.map(n => ({ ...n, data: null, summary: n.node_id === "q" ? "quarantined" : n.summary }))
		const w = mount(RunTimeline, { props: { nodes: live, simulated: false } })
		expect(w.text()).not.toContain("Simulated")
	})
})

describe("runTimeline duration bars", () => {
	const at = (sec: number) => new Date(Date.UTC(2026, 10, 23, 10, 0, sec)).toISOString()
	function node(id: string, status: PlaybookNodeRun["status"], start: number | null, end: number | null): PlaybookNodeRun {
		return { node_id: id, node_type: "format", status, summary: id, started_at: start === null ? null : at(start), finished_at: end === null ? null : at(end) }
	}
	/** Each row's bar by block: its place on the axis in %, or null for a row without one. */
	function bars(nodes: PlaybookNodeRun[]) {
		const w = mount(RunTimeline, { props: { nodes } })
		return Object.fromEntries(
			w.findAll(".rb-tl-row").map(r => {
				const bar = r.find(".rb-tl-bar")
				const track = r.find("[data-test=timeline-bar]")
				if (!bar.exists()) return [r.find(".rb-tl-name").text(), null]
				const style = (bar.element as HTMLElement).style
				return [r.find(".rb-tl-note").text().split(" · ")[1] ?? "", { left: Number.parseFloat(style.left), width: Number.parseFloat(style.width), tick: bar.classes().includes("is-tick"), tone: track.classes().find(c => c.startsWith("tone-")), title: track.attributes("title") }]
			})
		)
	}

	it("places every block on the run's one axis, from its start for as long as it took", () => {
		const b = bars([node("a", "ok", 0, 5), node("b", "error", 5, 20)])
		expect(b.a).toMatchObject({ left: 0, width: 25, tick: false, tone: "tone-success" })
		expect(b.b).toMatchObject({ left: 25, width: 75, tick: false, tone: "tone-error" })
		expect(b.a?.title).toMatch(/^Started at the start of the run · took /)
		expect(b.b?.title).toMatch(/^Started .+ into the run · took /)
	})

	it("a block under way runs to the end of the axis; one that ended without running is a tick", () => {
		const b = bars([node("a", "ok", 0, 10), node("s", "skipped", null, 5), node("r", "running", 6, null)])
		expect(b.r).toMatchObject({ left: 60, width: 40, tick: false })
		expect(b.r?.title).toMatch(/not finished$/)
		expect(b.s).toMatchObject({ left: 50, tick: true })
	})

	it("an instant block still shows, inside the axis even at its very end", () => {
		const b = bars([node("a", "ok", 0, 100), node("z", "ok", 100, 100)])
		expect(b.z?.width).toBe(1.5)
		expect((b.z?.left ?? 0) + (b.z?.width ?? 0)).toBeLessThanOrEqual(100)
	})

	it("a block with no time has none, and a run whose times are all the same draws none", () => {
		const some = mount(RunTimeline, { props: { nodes: [node("a", "ok", 0, 10), node("p", "pending", null, null)] } })
		expect(some.findAll("[data-test=timeline-bar]")).toHaveLength(1)
		const flat = mount(RunTimeline, { props: { nodes: [node("a", "ok", 3, 3), node("b", "ok", 3, 3)] } })
		expect(flat.find("[data-test=timeline-bar]").exists()).toBe(false)
	})
})

// --- D24: a sub-playbook's inner rows: their own label, an "in: <block>" badge, the exit join hidden
describe("runTimeline sub-playbook rows (D24)", () => {
	const INNER: PlaybookNodeRun[] = [
		{ node_id: "sub/ask", node_type: "prompt", status: "awaiting_prompt", summary: "", name: null },
		{ node_id: "sub/fmt", node_type: "format", status: "ok", summary: "", name: "enrich_ip__fmt" },
		{ node_id: "sub/b/c", node_type: "format", status: "ok", summary: "" },
		{ node_id: "sub/__exit", node_type: "join", status: "skipped", summary: "", name: null },
		{ node_id: "tail", node_type: "format", status: "skipped", summary: "" }
	]
	const labels = { sub: "Enrich IP", tail: "tail_1" }
	const typeLabels = { prompt: "Prompt", format: "Format", join: "Join" }

	function rowOf(w: ReturnType<typeof mount>, text: string) {
		return w.findAll(".rb-tl-row").find(r => r.find(".rb-tl-name").text().startsWith(text))
	}

	it("an inner row shows its own name or type label and the outer block's name as a badge", () => {
		const w = mount(RunTimeline, { props: { nodes: INNER, labels, typeLabels } })
		expect(rowOf(w, "Prompt")?.find(".rb-tl-ns").text()).toBe("in: Enrich IP")
		expect(rowOf(w, "enrich_ip__fmt")?.find(".rb-tl-ns").text()).toBe("in: Enrich IP")
		expect(rowOf(w, "tail_1")?.find(".rb-tl-ns").exists()).toBe(false)
	})

	it("a nested inner row shows its full path", () => {
		const w = mount(RunTimeline, { props: { nodes: INNER, labels, typeLabels } })
		const nested = w.findAll(".rb-tl-ns").map(n => n.text())
		expect(nested).toContain("in: Enrich IP › b")
	})

	it("hides the unnamed exit join, unless it is a block of its own (a reopened run)", () => {
		const w = mount(RunTimeline, { props: { nodes: INNER, labels, typeLabels } })
		expect(w.findAll(".rb-tl-row").length).toBe(4)
		expect(w.text()).not.toContain("Join")
		const reopened = mount(RunTimeline, { props: { nodes: INNER, labels: { ...labels, "sub/__exit": "join_1" }, typeLabels } })
		expect(reopened.findAll(".rb-tl-row").length).toBe(5)
		expect(reopened.text()).toContain("join_1")
	})

	it("marks the inner rows of the selected sub-playbook block, and a click emits the inner id", async () => {
		const w = mount(RunTimeline, { props: { nodes: INNER, labels, typeLabels, selectedId: "sub" } })
		const within = w.findAll(".rb-tl-row.is-within")
		expect(within.length).toBe(3)
		expect(rowOf(w, "tail_1")?.classes()).not.toContain("is-within")
		await rowOf(w, "Prompt")?.trigger("click")
		expect(w.emitted("select")?.[0]).toEqual(["sub/ask"])
	})

	it("a badge built from a hostile block name is text", () => {
		const w = mount(RunTimeline, { props: { nodes: INNER, labels: { sub: "<img src=x onerror=1>" }, typeLabels } })
		expect(w.find("img").exists()).toBe(false)
		expect(w.text()).toContain("in: <img src=x onerror=1>")
	})
})

describe("runTimeline focused inner row (D24 review fixes)", () => {
	const INNER: PlaybookNodeRun[] = [
		{ node_id: "sub/ask", node_type: "prompt", status: "ok", summary: "", name: "enrich_ip__ask_1" },
		{ node_id: "sub/fmt", node_type: "format", status: "ok", summary: "", name: "enrich_ip__fmt" },
		{ node_id: "tail", node_type: "format", status: "ok", summary: "" }
	]
	const labels = { sub: "enrich_ip", tail: "tail_1" }
	const typeLabels = { prompt: "Prompt", format: "Format" }
	function row(w: ReturnType<typeof mount>, label: string) {
		return w.findAll(".rb-tl-row").find(r => r.find(".rb-tl-name .brk").text() === label)
	}

	it("the clicked inner row gets the solid outline and aria-current; its siblings keep the dashed one", () => {
		const w = mount(RunTimeline, { props: { nodes: INNER, labels, typeLabels, selectedId: "sub", focusId: "sub/fmt" } })
		expect(row(w, "fmt")?.classes()).toContain("is-selected")
		expect(row(w, "fmt")?.classes()).not.toContain("is-within")
		expect(row(w, "fmt")?.attributes("aria-current")).toBe("true")
		expect(row(w, "ask_1")?.classes()).toContain("is-within")
		expect(row(w, "ask_1")?.classes()).not.toContain("is-selected")
	})

	it("a focus outside the selected block marks nothing", () => {
		const w = mount(RunTimeline, { props: { nodes: INNER, labels, typeLabels, selectedId: "tail", focusId: "sub/fmt" } })
		expect(row(w, "fmt")?.classes()).not.toContain("is-selected")
		expect(row(w, "tail_1")?.classes()).toContain("is-selected")
	})

	it("an inner name drops the outer prefix its badge already shows", () => {
		const w = mount(RunTimeline, { props: { nodes: INNER, labels, typeLabels } })
		expect(row(w, "ask_1")?.find(".rb-tl-ns").text()).toBe("in: enrich_ip")
		expect(w.text()).not.toContain("enrich_ip__ask_1")
	})
})

describe("runTimeline in-flight rows", () => {
	function started(status: PlaybookNodeRun["status"], summary = ""): PlaybookNodeRun {
		return { node_id: "x", node_type: "format", status, summary, data: null, started_at: "2026-11-23T10:00:01Z", finished_at: null } as PlaybookNodeRun
	}
	function row(n: PlaybookNodeRun) {
		const w = mount(RunTimeline, { props: { nodes: [n] } })
		return { note: w.find(".rb-tl-note").text(), timed: w.find(".rb-tl-dur").exists() }
	}

	it("a started, unfinished block reads what it is doing under its name, and shows no duration", () => {
		expect(row(started("awaiting_prompt"))).toEqual({ note: "Waiting for answer", timed: false })
		expect(row(started("awaiting_approval"))).toEqual({ note: "Awaiting approval", timed: false })
		expect(row(started("running"))).toEqual({ note: "Running", timed: false })
		expect(row(started("interrupted"))).toEqual({ note: "Interrupted", timed: false })
		expect(row(started("cancelled"))).toEqual({ note: "Cancelled", timed: false })
		expect(row(started("expired"))).toEqual({ note: "Approval expired", timed: false })
	})

	it("a waiting or cancelled block whose own text opens with its state says it once; any other text keeps the state word first", () => {
		expect(row(started("awaiting_prompt", "Waiting for an answer: Isolate it?")).note).toBe("Waiting for an answer: Isolate it?")
		expect(row(started("awaiting_approval", "Awaiting approval to run a change action")).note).toBe("Awaiting approval to run a change action")
		expect(row(started("awaiting_approval", "Isolates host-1")).note).toBe("Awaiting approval · Isolates host-1")
		expect(row(started("cancelled", "Cancelled with the run")).note).toBe("Cancelled with the run")
		expect(row(started("running", "Running the hunt")).note).toBe("Running · Running the hunt")
	})
})

// --- CF-7: the failure-path skip texts are shown exactly as the backend sent them --------------------------
describe("runTimeline: failure-path skips (CF-7)", () => {
	const TEXTS = [
		"Skipped: an upstream block failed, so its failure path was taken instead of this one",
		"Skipped: on a failure path, and the upstream block did not fail",
		"Skipped: an upstream block may have run but did not confirm it, so neither of its paths ran",
		"Dry run — would run only if an upstream block fails",
		"Dry run — would run only if an upstream block fails; would be refused: <b>untrusted</b> command input"
	]

	it("each fixed skip text is on its row, whole and as text", () => {
		const nodes: PlaybookNodeRun[] = TEXTS.map((summary, i) => ({ node_id: `s${i}`, node_type: "format", status: "skipped", summary, data: { dry_run: true, failure_path: true } }))
		const w = mount(RunTimeline, { props: { nodes } })
		const notes = w.findAll(".rb-tl-note").map(n => n.text())
		for (const t of TEXTS) expect(notes).toContain(`Skipped · ${t}`)
		expect(w.find(".rb-tl-note b").exists()).toBe(false)
	})

	it("an error after which the block may have run reads 'Error — may have run'", () => {
		const nodes: PlaybookNodeRun[] = [{ node_id: "q", node_type: "velociraptor_quarantine", status: "error", summary: "", error: "timed out", data: { may_have_run: true } }]
		const w = mount(RunTimeline, { props: { nodes } })
		expect(w.find(".rb-tl-note").text()).toBe("Error — may have run · timed out")
	})
})

// DE-3: a dry run's executed row reads "Would run" in the info tone, never "OK" in green.
describe("runTimeline: dry-run rows (DE-3)", () => {
	it("a dry-run ok row reads 'Would run · Dry run — would execute' with an info dot", () => {
		const nodes: PlaybookNodeRun[] = [
			{ node_id: "d", node_type: "format", status: "ok", summary: "Dry run — would execute", finished_at: "2026-11-25T10:00:03Z", data: { dry_run: true, resolved_inputs: {} } }
		]
		const w = mount(RunTimeline, { props: { nodes } })
		expect(w.find(".rb-tl-note").text().startsWith("Would run · Dry run — would execute")).toBe(true)
		expect(w.find(".rb-tl-dot").classes()).toContain("tone-info")
		expect(w.find(".tone-success").exists()).toBe(false)
		expect(w.text()).not.toMatch(/\bOK\b/)
	})

	it("a dry run's failure-path skip keeps its own text; a live ok row is unchanged", () => {
		const nodes: PlaybookNodeRun[] = [
			{ node_id: "s", node_type: "format", status: "skipped", summary: "Dry run — would run only if an upstream block fails", data: { dry_run: true, failure_path: true } },
			{ node_id: "l", node_type: "format", status: "ok", summary: "formatted", started_at: "2026-11-25T10:00:01Z", finished_at: "2026-11-25T10:00:02Z" }
		]
		const notes = mount(RunTimeline, { props: { nodes } }).findAll(".rb-tl-note").map(n => n.text())
		expect(notes).toContain("Skipped · Dry run — would run only if an upstream block fails")
		expect(notes).toContain("OK · formatted")
	})
})

describe("runTimeline decision cards (board A5)", () => {
	const mountWithCard = () =>
		mount(RunTimeline, {
			props: { nodes: [{ node_id: "q", node_type: "velociraptor_quarantine", status: "awaiting_approval" } as PlaybookNodeRun] },
			slots: { after: () => h("div", { class: "card" }, [h("p", "Waiting for an approver"), h("button", "Deny")]) }
		})

	it("a click on a card's text selects its block, one on its buttons doesn't", async () => {
		const w = mountWithCard()
		await w.find(".card button").trigger("click")
		expect(w.emitted("select")).toBeUndefined()
		await w.find(".card p").trigger("click")
		expect(w.emitted("select")).toEqual([["q"]])
	})

	it("the row stays in the page for the keyboard, whatever the card shows in its place", async () => {
		const row = mountWithCard().find(".rb-tl-row")
		expect(row.attributes("tabindex")).toBe("0")
		expect(row.text()).toContain("velociraptor_quarantine")
	})
})
