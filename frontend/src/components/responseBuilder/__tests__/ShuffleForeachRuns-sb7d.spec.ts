/**
 * SB-7D: a for-each Shuffle read block's runs in the Data pane, one row per item in list order: the item text whole
 * (a "shortened" tag when the server cut it), the status word, the server's error verbatim ("Not sent: …"), the
 * execution id with a copy button, the server's counts and its cap note, the relaunch hint when the app-run cap left
 * every item unsent, the earlier attempts collapsed (no Check in Shuffle anywhere), and the reason Check in Shuffle
 * isn't offered. Every value is text (hidden characters marked). Nothing renders for a result that isn't a for-each.
 * The recovery card of an interrupted for-each read says why there is no check.
 */
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { flushPromises, mount } from "@vue/test-utils"
import { afterEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import RecoveryCard from "../RecoveryCard.vue"
import { SHUFFLE_CHECK_LABEL } from "../shuffle"
import {
	FOREACH_ITEMS_CUT,
	FOREACH_NOT_CHECKABLE,
	NOT_CHECKABLE_LEAD,
	RUN_CAP_REACHED,
	RUN_CAP_RELAUNCH,
	SHORTENED_HINT,
	SHORTENED_TAG
} from "../shuffleForeach"
import ShuffleForeachRuns from "../ShuffleForeachRuns.vue"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({
		name: "Icon",
		props: { name: String, size: Number },
		setup: props => () => h("i", { class: "icon-stub", "data-icon": props.name })
	})
}))

const ZWSP = "​"
const RLO = "‮"
const STOPPED = "Not sent: the block stopped before this item"

afterEach(() => vi.unstubAllGlobals())

function row(index: number, over: Record<string, unknown> = {}): Record<string, unknown> {
	return { index, item: `host-${index}`, status: "ok", execution_id: `EXEC-${index}`, result: { verdict: `v${index}` }, error: null, ...over }
}

function render(data: unknown) {
	return mount(ShuffleForeachRuns, { props: { data }, attachTo: document.body })
}

describe("shuffleForeachRuns (SB-7D)", () => {
	it("lists every item in item order with its status, text and execution id", () => {
		const w = render({
			count: 3,
			ok: 2,
			failed: 1,
			not_sent: 0,
			runs: [row(2, { status: "error", result: null, error: "Shuffle answered with an error" }), row(0), row(1)]
		})
		const rows = w.findAll(".rb-sfe-row")
		expect(rows.map(r => r.find(".rb-sfe-pos").text())).toEqual(["Item 1", "Item 2", "Item 3"])
		expect(rows.map(r => r.find(".rb-sfe-item").text())).toEqual(["host-0", "host-1", "host-2"])
		expect(rows.map(r => r.find(".rb-sfe-status").text())).toEqual(["OK", "OK", "Error"])
		expect(rows[0].find(".rb-sfe-exec").text()).toContain("EXEC-0")
		expect(rows[2].find(".rb-sfe-error").text()).toBe("Shuffle answered with an error")
		expect(rows[0].attributes("title")).toBe("runs.0")
		expect(w.find(".rb-sfe-counts").text()).toBe("Ran for 3 · 2 ok · 1 failed · 0 not sent")
		w.unmount()
	})

	it("tags a shortened item, explains it, and shows the whole text it got", () => {
		const long = "x".repeat(500)
		const w = render({ runs: [row(0, { item: long, item_truncated: true }), row(1)] })
		const [first, second] = w.findAll(".rb-sfe-row")
		expect(first.find(".rb-sfe-tag").text()).toBe(SHORTENED_TAG)
		expect(first.find(".rb-sfe-tag").attributes("title")).toBe(SHORTENED_HINT)
		expect(first.text()).toContain(SHORTENED_HINT)
		expect(first.find(".rb-sfe-item").text()).toBe(long)
		expect(second.find(".rb-sfe-tag").exists()).toBe(false)
		w.unmount()
	})

	it("marks hidden characters in an item and never renders data as markup", () => {
		const w = render({ runs: [row(0, { item: `a${ZWSP}b${RLO}<img src=x onerror=alert(1)>` })] })
		const text = w.find(".rb-sfe-item").text()
		expect(text).toContain("⟨U+200B⟩")
		expect(text).toContain("⟨U+202E⟩")
		expect(text).toContain("<img src=x onerror=alert(1)>")
		expect(w.find("img").exists()).toBe(false)
		w.unmount()
	})

	it("shows a Not sent row's text as the server wrote it", () => {
		const w = render({ runs: [row(0), row(1, { status: "not_sent", execution_id: null, result: null, error: STOPPED })], not_sent: 1 })
		const notSent = w.findAll(".rb-sfe-row")[1]
		expect(notSent.find(".rb-sfe-status").text()).toBe("Not sent")
		expect(notSent.find(".rb-sfe-error").text()).toBe(STOPPED)
		expect(notSent.find(".rb-sfe-exec").exists()).toBe(false)
		expect(w.text()).not.toContain(RUN_CAP_RELAUNCH)
		w.unmount()
	})

	it("says the list was cut, from the server's numbers and note", () => {
		const w = render({ count: 10, ok: 10, failed: 0, not_sent: 0, runs: [row(0)], item_cap: { limit: 10, total: 14, note: FOREACH_ITEMS_CUT } })
		expect(w.text()).toContain(`The list held 14 items; ${FOREACH_ITEMS_CUT}`)
		w.unmount()
	})

	it("shows the run-cap text and suggests launching again when no item was sent", () => {
		const capped = (i: number) => row(i, { status: "not_sent", execution_id: null, result: null, error: RUN_CAP_REACHED })
		const w = render({ count: 0, ok: 0, failed: 0, not_sent: 2, runs: [capped(0), capped(1)] })
		expect(w.findAll(".rb-sfe-error").map(e => e.text())).toEqual([RUN_CAP_REACHED, RUN_CAP_REACHED])
		expect(w.text()).toContain(RUN_CAP_RELAUNCH)
		expect(RUN_CAP_RELAUNCH).toContain("Launch the playbook again")
		w.unmount()
	})

	it("keeps earlier attempts collapsed, then lists them with a copyable execution id and no Check in Shuffle", async () => {
		const writeText = vi.fn(async () => {})
		vi.stubGlobal("navigator", { clipboard: { writeText } })
		const w = render({
			runs: [row(0)],
			previous_shuffle_item_runs: [
				{ item: 0, attempt: 0, execution_id: "OLD-0", org_ref: "ORG-SECRET" },
				{ item: 1, attempt: 0, execution_id: "OLD-1" }
			]
		})
		const toggle = w.find(".rb-sfe-toggle")
		expect(toggle.text()).toContain("Earlier attempts")
		expect(toggle.attributes("aria-expanded")).toBe("false")
		expect(w.find(".rb-sfe-previous ul").exists()).toBe(false)
		await toggle.trigger("click")
		expect(toggle.attributes("aria-expanded")).toBe("true")
		const items = w.findAll(".rb-sfe-previous li")
		expect(items.map(i => i.text().replace(/\s+/g, " "))).toEqual([
			expect.stringContaining("First run · Item 1 · execution OLD-0"),
			expect.stringContaining("First run · Item 2 · execution OLD-1")
		])
		await items[1].find("button.rb-sfe-copy").trigger("click")
		await flushPromises()
		expect(writeText).toHaveBeenCalledWith("OLD-1")
		expect(items[1].text()).toContain("copied")
		// the earlier attempts carry no check: only the footer names the button, to say why it isn't offered
		expect(w.find(".rb-sfe-previous").text()).not.toContain(SHUFFLE_CHECK_LABEL)
		expect(w.findAll("button").some(b => b.text().trim() === SHUFFLE_CHECK_LABEL)).toBe(false)
		expect(w.text()).not.toContain("ORG-SECRET")
		w.unmount()
	})

	it("says why Check in Shuffle isn't offered", () => {
		const w = render({ runs: [row(0)] })
		expect(w.text()).toContain(`${NOT_CHECKABLE_LEAD}${FOREACH_NOT_CHECKABLE}`)
		w.unmount()
	})

	it("lists the items' runs as they started when there are no rows yet (an interrupted block)", () => {
		const w = render({ shuffle_item_runs: [{ item: 1, execution_id: "START-1", started_at: "2026-11-26T10:00:00Z" }] })
		expect(w.find(".rb-sfe-started").text().replace(/\s+/g, " ")).toContain("Item 2 · execution START-1")
		w.unmount()
	})

	it("renders nothing for a result that isn't a for-each", () => {
		for (const data of [{ status: "SUCCESS", execution_id: "E1", result: {} }, { count: 2, ok: 2, failed: 0, items: [], results: [] }, null]) {
			const w = render(data)
			expect(w.find(".rb-sfe").exists()).toBe(false)
			w.unmount()
		}
	})
})

describe("recovery card of an interrupted for-each Shuffle read (SB-7D)", () => {
	function interrupted(over: Partial<PlaybookNodeRun> = {}): PlaybookNodeRun {
		return {
			node_id: "s1",
			node_type: "shuffle_action_read",
			status: "interrupted",
			summary: "",
			data: { shuffle_item_runs: [{ item: 0, execution_id: "E-0" }], restarted: true },
			can_settle: true,
			settle_outcomes: ["rerun", "skip"],
			...over
		}
	}
	function renderCard(result: PlaybookNodeRun) {
		return mount(RecoveryCard, { props: { nodeId: "s1", result, risk: "read" }, global: { provide: { [BuilderKey]: {} } } })
	}

	it("says why there is no check, and offers no Check in Shuffle", () => {
		const w = renderCard(interrupted())
		expect(w.text()).toContain(FOREACH_NOT_CHECKABLE)
		expect(w.findAll("button").some(b => b.text().trim() === SHUFFLE_CHECK_LABEL)).toBe(false)
		expect(w.text()).toContain("Re-run reads again")
	})

	it("says nothing of it for a single Shuffle block", () => {
		const w = renderCard(interrupted({ node_type: "shuffle_action_write", data: { may_have_run: true } }))
		expect(w.text()).not.toContain(FOREACH_NOT_CHECKABLE)
	})
})
