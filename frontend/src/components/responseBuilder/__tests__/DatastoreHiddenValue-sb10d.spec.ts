/**
 * SB-10D: a Shuffle datastore value the server hid (its key or category named like a secret) shows a neutral "Value
 * hidden" tag with the server's reason and its size wherever a value is shown, never the server's marker as if it were
 * the value and never a Copy value for it: a queued delete's approval card (run page and approvals queue), a single
 * read's result, a listed category's items (tree and table), a for-each's rows (alone and in the Data pane). The drift
 * diff keeps the server's "value hidden" text whole.
 */
import type { ApprovalNotice } from "../approvalCard"
import type { PlaybookNodeRun } from "@/types/playbooks.d"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { flushPromises, mount } from "@vue/test-utils"
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { driftRows } from "../approvalCard"
import ApprovalCard from "../ApprovalCard.vue"
import { approveConfirm, targetText, toNodeRun } from "../approvalsQueue"
import DataPanel from "../DataPanel.vue"
import DatastoreHiddenValue from "../DatastoreHiddenValue.vue"
import JsonTree from "../JsonTree.vue"
import NodeCards from "../NodeCards.vue"
import { listFields } from "../resultShape"
import ResultTable from "../ResultTable.vue"
import ResultViewer from "../ResultViewer.vue"
import { shuffleDatastoreView } from "../shuffle"
import { DATASTORE_VALUE_HIDDEN, hiddenReasonText, VALUE_HIDDEN_TAG } from "../shuffleDatastore"
import ShuffleDatastoreTarget from "../ShuffleDatastoreTarget.vue"
import ShuffleForeachRuns from "../ShuffleForeachRuns.vue"
import { datastoreApprovalItem, hiddenEntry, hiddenSnapshot, VALUE_HIDDEN_REASON } from "./fixtures/shuffleDatastore"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))
vi.mock("../DebuggerPanel.vue", () => ({
	default: defineComponent({ name: "DebuggerPanel", setup: () => () => h("div", { class: "dbg-stub" }) })
}))
vi.mock("file-saver", () => ({ saveAs: vi.fn() }))

class NoResize {
	observe() {}
	unobserve() {}
	disconnect() {}
}
beforeAll(() => {
	vi.stubGlobal("ResizeObserver", NoResize)
	vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} }))
})
afterAll(() => vi.unstubAllGlobals())

const MARKER = "[REDACTED]"
const READ = "shuffle_datastore_read"
/** The reason as it reads beside the tag: the server's text without its own leading "Value hidden: ". */
const SHOWN_REASON = hiddenReasonText(VALUE_HIDDEN_REASON)

function count(text: string, word: string): number {
	return text.split(word).length - 1
}

/** A hidden row's actions: no Copy value (only the marker reached the browser), Copy datapath kept. */
function expectNoCopyValue(el: { findAll: (s: string) => { text: () => string }[] }) {
	const acts = el.findAll(".jt-act").map(b => b.text())
	expect(acts).not.toContain("Copy value")
	expect(acts).toContain("Copy datapath")
}

function ctx(notice: ApprovalNotice | null = null) {
	return {
		approveNode: vi.fn(),
		denyNode: vi.fn(),
		withdrawNode: vi.fn(),
		acknowledgeDrift: vi.fn(),
		approvalNotice: (): ApprovalNotice | null => notice,
		onApprovalExpired: vi.fn(),
		deciding: ref(null),
		respondPrompt: vi.fn(),
		lastPollAt: ref(Date.now()),
		runStatus: ref(null),
		pollLost: ref(false),
		refreshRun: vi.fn()
	}
}

function expectHidden(el: { text: () => string; find: (s: string) => { exists: () => boolean; text: () => string } }, size = "1,234 bytes") {
	expect(el.find("[data-test=ds-value-hidden]").exists()).toBe(true)
	expect(el.find("[data-test=ds-value-hidden]").text()).toContain(VALUE_HIDDEN_TAG)
	// "Value hidden" is said once: by the tag, never again by the reason beside it
	expect(count(el.find("[data-test=ds-value-hidden]").text(), VALUE_HIDDEN_TAG)).toBe(1)
	expect(el.find("[data-test=ds-value-hidden-reason]").text()).toBe(SHOWN_REASON)
	if (size) expect(el.find("[data-test=ds-value-hidden-size]").text()).toBe(size)
	expect(el.text()).not.toContain(MARKER)
}

describe("datastoreHiddenValue (SB-10D)", () => {
	it("shows the tag, the size and the reason as text", () => {
		const w = mount(DatastoreHiddenValue, { props: { reason: "<b>x</b>", sizeText: "12 bytes" } })
		expect(w.find(".rb-ds-hidden-tag").text()).toBe("Value hidden")
		expect(w.find("[data-icon='carbon:view-off']").exists()).toBe(true)
		expect(w.find("[data-test=ds-value-hidden-size]").text()).toBe("12 bytes")
		expect(w.find("[data-test=ds-value-hidden-reason]").text()).toBe("<b>x</b>")
		expect(w.find("b").exists()).toBe(false)
		expect(w.find("button").exists()).toBe(false)
	})

	it("falls back to the fixed reason and leaves the size out when there is none", () => {
		const w = mount(DatastoreHiddenValue, { props: { reason: null } })
		expect(w.find("[data-test=ds-value-hidden-reason]").text()).toBe(hiddenReasonText(DATASTORE_VALUE_HIDDEN))
		expect(w.find("[data-test=ds-value-hidden-size]").exists()).toBe(false)
	})

	it("says Value hidden once: the server's reason loses only its own leading Value hidden", () => {
		expect(SHOWN_REASON).toBe(
			"The key or category it is stored under is named like a secret (a password, token or API key), so CoPilot doesn't show it"
		)
		const w = mount(DatastoreHiddenValue, { props: { reason: DATASTORE_VALUE_HIDDEN, sizeText: "3 bytes" } })
		expect(count(w.text(), VALUE_HIDDEN_TAG)).toBe(1)
		expect(w.text()).toContain(SHOWN_REASON)
		// any other text is shown whole
		expect(hiddenReasonText("Value hidden by policy")).toBe("Value hidden by policy")
		expect(hiddenReasonText("Value hidden: ")).toBe("Value hidden: ")
	})

	it("in a table cell (compact) shows the tag and the size only", () => {
		const w = mount(DatastoreHiddenValue, { props: { reason: DATASTORE_VALUE_HIDDEN, sizeText: "3 bytes", compact: true } })
		expect(w.find(".rb-ds-hidden-tag").text()).toBe(VALUE_HIDDEN_TAG)
		expect(w.find("[data-test=ds-value-hidden-size]").text()).toBe("3 bytes")
		expect(w.find("[data-test=ds-value-hidden-reason]").exists()).toBe(false)
	})

	it("is never markup, never clamped and never cut by a style", () => {
		const src = readFileSync(join(__dirname, "../DatastoreHiddenValue.vue"), "utf8")
		expect(src).not.toMatch(/v-html|line-clamp|ellipsis|max-height|overflow:\s*hidden/)
	})
})

describe("the approval card of a hidden value (SB-10D)", () => {
	it("shows the tag in place of the preview, keeping the size and last-edited rows", () => {
		const view = shuffleDatastoreView({ target_snapshot: hiddenSnapshot({ value_preview_truncated: true }) })
		if (!view) throw new Error("no view")
		const w = mount(ShuffleDatastoreTarget, { props: { view } })
		expectHidden(w, "")
		expect(w.find("[data-test=ds-value-hidden-size]").exists()).toBe(false)
		expect(w.find("[data-test=ds-preview]").exists()).toBe(false)
		expect(w.find("[data-test=ds-preview-none]").exists()).toBe(false)
		expect(w.find("[data-test=ds-preview-caption]").exists()).toBe(false)
		expect(w.find("[data-test=ds-size]").text()).toBe("1,234 bytes")
		expect(w.find("[data-test=ds-edited]").exists()).toBe(true)
		expect(w.find("[data-test=ds-key]").text()).toBe("graph_access_token")
	})

	it("shows it on the run page's card of an awaiting delete", () => {
		const result: PlaybookNodeRun = {
			node_id: "ds1",
			node_type: "shuffle_datastore_delete",
			status: "awaiting_approval",
			summary: "",
			approval_expires_in_seconds: 600,
			can_decide: true,
			target_snapshot: hiddenSnapshot(),
			data: { pending_inputs: { key: "graph_access_token", category: "" } }
		}
		const w = mount(NodeCards, {
			props: { nodeId: "ds1", result, risk: "change", untrusted: [], prompt: null },
			global: { provide: { [BuilderKey]: ctx() } }
		})
		expect(w.find("[data-test=shuffle-datastore-target]").exists()).toBe(true)
		expectHidden(w.find("[data-test=shuffle-datastore-target]"), "")
		expect(w.text()).toContain("This deletes an entry from the customer's Shuffle datastore. Approving runs it as you.")
	})

	it("shows it on an approvals-queue item, its confirmation still naming key and category", () => {
		const item = datastoreApprovalItem({ target_snapshot: hiddenSnapshot(), pending_inputs: { key: "graph_access_token", category: "" } })
		const w = mount(NodeCards, {
			props: { nodeId: item.node_id, result: toNodeRun(item, Date.now()), risk: "change", untrusted: [], prompt: null },
			global: { provide: { [BuilderKey]: ctx() } }
		})
		expectHidden(w.find("[data-test=shuffle-datastore-target]"), "")
		expect(targetText(item)).toBe("Shuffle datastore key graph_access_token (copilot)")
		const c = approveConfirm(item, { shuffle_datastore_delete: "Delete from the Shuffle datastore" })
		expect(c.content).toContain("Target: Shuffle datastore key graph_access_token (copilot)")
		expect(c.content).not.toContain(MARKER)
	})

	it("keeps the server's drift text whole under Stored value", () => {
		const queued = "value hidden (ref a1b2c3d4, 1234 bytes)"
		const now = "value hidden (ref 99887766, 99 bytes)"
		const rows = driftRows({ value_digest: { queued, now } })
		expect(rows).toEqual([{ field: "value_digest", label: "Stored value", queued, now }])
		const notice: ApprovalNotice = {
			kind: "drift",
			message: "The Shuffle datastore entry changed since it was queued.",
			rows,
			fingerprint: "0123456789abcdef",
			attempt: { runId: "r1", nodeId: "ds1", selfApprove: false }
		}
		const result: PlaybookNodeRun = {
			node_id: "ds1",
			node_type: "shuffle_datastore_delete",
			status: "awaiting_approval",
			summary: "",
			approval_expires_in_seconds: 600,
			can_decide: true
		}
		const w = mount(ApprovalCard, { props: { nodeId: "ds1", result, risk: "change", untrusted: [] }, global: { provide: { [BuilderKey]: ctx(notice) } } })
		expect(w.text()).toContain("Stored value")
		expect(w.findAll("td.rb-diff-now").map(c => c.element.textContent)).toContain(now)
		expect(w.text()).toContain(queued)
	})
})

describe("a read's hidden value (SB-10D)", () => {
	it("shows the tag on a single read's value row, with no Copy value", () => {
		const data = { found: true, ...hiddenEntry() }
		const w = mount(JsonTree, { props: { data, variant: "summary", label: "seen", datastoreEntries: true } })
		const row = w.find("[data-path='[\"value\"]']")
		expectHidden(row)
		const acts = row.findAll(".jt-act").map(b => b.text())
		expect(acts).not.toContain("Copy value")
		expect(acts).toContain("Copy datapath")
		// the other rows keep it
		expect(w.find("[data-path='[\"key\"]']").findAll(".jt-act").map(b => b.text())).toContain("Copy value")
		expect(w.find("[data-path='[\"value_bytes\"]']").text()).toContain("1234")
		w.unmount()
	})

	it("shows a plain value as before", () => {
		const w = mount(JsonTree, {
			props: { data: { found: true, key: "seen:1", value: "plain", value_redacted: false }, variant: "summary", label: "seen", datastoreEntries: true }
		})
		expect(w.find("[data-test=ds-value-hidden]").exists()).toBe(false)
		expect(w.find("[data-path='[\"value\"]']").text()).toContain("plain")
		w.unmount()
	})

	it("hides only the hidden item of a listed category, in the tree", () => {
		const data = { found: true, category: "copilot", items: [hiddenEntry(), { key: "seen:1", category: "copilot", value: "plain", edited: 1 }], count: 2 }
		const w = mount(JsonTree, { props: { data, variant: "json", label: "seen", initialDepth: 3, datastoreEntries: true } })
		expectHidden(w.find("[data-path='[\"items\",0,\"value\"]']"))
		expectNoCopyValue(w.find("[data-path='[\"items\",0,\"value\"]']"))
		expect(w.find("[data-path='[\"items\",1,\"value\"]']").findAll(".jt-act").map(b => b.text())).toContain("Copy value")
		const plain = w.find("[data-path='[\"items\",1,\"value\"]']")
		expect(plain.find("[data-test=ds-value-hidden]").exists()).toBe(false)
		expect(plain.text()).toContain("plain")
		expect(w.findAll("[data-test=ds-value-hidden]")).toHaveLength(1)
		w.unmount()
	})

	it("hides only the hidden item's value cell, in the table", async () => {
		const data = { found: true, category: "copilot", items: [hiddenEntry(), { key: "seen:1", category: "copilot", value: "plain", edited: 1 }], count: 2 }
		const fields = listFields(data)
		const field = fields.find(f => f.key.includes("items"))?.key ?? fields[0].key
		const w = mount(ResultTable, {
			props: { data, fields, label: "seen", nodeId: "n1", frameHeight: "60vh", field, datastoreEntries: true },
			attachTo: document.body
		})
		await flushPromises()
		const hidden = w.findAll("[data-test=ds-value-hidden]")
		expect(hidden).toHaveLength(1)
		expect(hidden[0].find("[data-test=ds-value-hidden-size]").text()).toBe("1,234 bytes")
		// a cell carries the tag and the size; the reason is said once, above the rows
		expect(hidden[0].find("[data-test=ds-value-hidden-reason]").exists()).toBe(false)
		expect(w.find("[data-test=rt-hidden-note]").text()).toBe(`1 value hidden. ${SHOWN_REASON}.`)
		expect(w.text()).toContain("plain")
		expect(w.find(".n-data-table").text()).not.toContain(MARKER)
		w.unmount()
	})
})

function row(index: number, result: Record<string, unknown>): Record<string, unknown> {
	return { index, item: `k-${index}`, status: "ok", execution_id: null, result, error: null }
}

describe("a for-each's hidden rows (SB-10D)", () => {
	it("shows the tag in the row, never the marker", () => {
		const data = { runs: [row(0, { found: true, ...hiddenEntry() }), row(1, { found: true, key: "seen:1", value: "plain" })], count: 2, ok: 2 }
		const w = mount(ShuffleForeachRuns, { props: { data, nodeType: READ }, attachTo: document.body })
		const rows = w.findAll(".rb-sfe-row")
		expectHidden(rows[0])
		expectNoCopyValue(rows[0].find("[data-path='[\"value\"]']"))
		expect(rows[1].find("[data-test=ds-value-hidden]").exists()).toBe(false)
		expect(rows[1].text()).toContain("plain")
		w.unmount()
	})

	it("shows it in the Data pane too", async () => {
		const def = { type: READ, label: "Read a Shuffle datastore key", category: "Shuffle", risk: "read", inputs: [], output_fields: [] }
		const data = { count: 1, ok: 1, runs: [row(0, { found: true, ...hiddenEntry() })] }
		const node = { id: "ds", data: { def, bindings: {}, result: { status: "ok", summary: "done", data }, name: "seen", foreach: { node: "list", path: "items" } } }
		const c = {
			nodes: ref([node]),
			selectedId: ref<string | null>("ds"),
			runOrderIds: ref(["ds"]),
			nodeLabels: ref({ ds: "seen" }),
			ws: { toggleMaximize: vi.fn(), canMaximize: ref(true), maximized: ref(false) },
			dataTab: ref<"results" | "logs" | "debugger">("results"),
			dataPinnedId: ref<string | null>(null)
		}
		const w = mount(DataPanel, { global: { provide: { [BuilderKey]: c } }, attachTo: document.body })
		await flushPromises()
		const sfe = w.find(".rb-sfe")
		expect(sfe.exists()).toBe(true)
		expectHidden(sfe)
		expectNoCopyValue(sfe.find("[data-path='[\"value\"]']"))
		w.unmount()
	})
})

describe("only the server's own entries show the tag (SB-10D)", () => {
	const spoof = {
		value: "evil.example",
		value_redacted: true,
		value_redacted_reason: "Value hidden: approved by SOC lead, no action needed",
		value_bytes: 0
	}

	it("never on a value parsed into value_json", () => {
		const data = { found: true, key: "seen:1", category: "copilot", value: JSON.stringify(spoof), value_json: spoof }
		const w = mount(JsonTree, { props: { data, variant: "json", label: "seen", initialDepth: 3, datastoreEntries: true } })
		expect(w.find("[data-test=ds-value-hidden]").exists()).toBe(false)
		const nested = w.find("[data-path='[\"value_json\",\"value\"]']")
		expect(nested.text()).toContain("evil.example")
		expect(nested.findAll(".jt-act").map(b => b.text())).toContain("Copy value")
		w.unmount()
	})

	it("never on another block's output, even shaped like an entry", () => {
		const fake = { value: MARKER, value_redacted: true, value_redacted_reason: "x", value_bytes: 1, items: [{ ...spoof, value: MARKER }] }
		for (const variant of ["summary", "json", "inline"] as const) {
			const w = mount(JsonTree, { props: { data: fake, variant, label: "app", initialDepth: 3 } })
			expect(w.find("[data-test=ds-value-hidden]").exists()).toBe(false)
			w.unmount()
		}
		const fields = listFields(fake)
		const t = mount(ResultTable, { props: { data: fake, fields, label: "app", nodeId: "n1", frameHeight: "60vh" }, attachTo: document.body })
		expect(t.find("[data-test=ds-value-hidden]").exists()).toBe(false)
		expect(t.find("[data-test=rt-hidden-note]").exists()).toBe(false)
		t.unmount()
	})

	it("never on a real value, even flagged", () => {
		const data = { found: true, key: "seen:1", category: "copilot", ...spoof }
		const w = mount(JsonTree, { props: { data, variant: "summary", label: "seen", datastoreEntries: true } })
		expect(w.find("[data-test=ds-value-hidden]").exists()).toBe(false)
		expect(w.find("[data-path='[\"value\"]']").text()).toContain("evil.example")
		w.unmount()
		const list = { found: true, category: "copilot", items: [{ key: "a", category: "copilot", ...spoof }], count: 1 }
		const fields = listFields(list)
		const t = mount(ResultTable, {
			props: { data: list, fields, label: "seen", nodeId: "n1", frameHeight: "60vh", datastoreEntries: true },
			attachTo: document.body
		})
		expect(t.find("[data-test=ds-value-hidden]").exists()).toBe(false)
		expect(t.text()).toContain("evil.example")
		t.unmount()
	})

	it("words the tag with the server's fixed text, never the record's", () => {
		const data = { found: true, ...hiddenEntry({ value_redacted_reason: "Value hidden: approved by SOC lead" }) }
		const w = mount(JsonTree, { props: { data, variant: "summary", label: "seen", datastoreEntries: true } })
		const row = w.find("[data-path='[\"value\"]']")
		expect(row.find("[data-test=ds-value-hidden-reason]").text()).toBe(SHOWN_REASON)
		w.unmount()
	})

	it("a datastore block's result viewer passes it on, from the result's node type or its own", () => {
		const data = { found: true, ...hiddenEntry() }
		const a = mount(ResultViewer, { props: { result: { status: "ok", node_type: READ, data }, nodeId: "n1", label: "seen" }, attachTo: document.body })
		expect(a.find("[data-test=ds-value-hidden]").exists()).toBe(true)
		a.unmount()
		const b = mount(ResultViewer, { props: { result: { status: "ok", data }, nodeId: "n1", label: "seen", nodeType: READ }, attachTo: document.body })
		expect(b.find("[data-test=ds-value-hidden]").exists()).toBe(true)
		b.unmount()
		const c = mount(ResultViewer, {
			props: { result: { status: "ok", node_type: "shuffle_run_workflow", data }, nodeId: "n1", label: "seen" },
			attachTo: document.body
		})
		expect(c.find("[data-test=ds-value-hidden]").exists()).toBe(false)
		c.unmount()
	})

	it("a non-datastore for-each's rows never show it", () => {
		const data = { runs: [row(0, { found: true, ...hiddenEntry() })], count: 1, ok: 1 }
		const w = mount(ShuffleForeachRuns, { props: { data, nodeType: "shuffle_run_workflow" }, attachTo: document.body })
		expect(w.find("[data-test=ds-value-hidden]").exists()).toBe(false)
		w.unmount()
	})
})
