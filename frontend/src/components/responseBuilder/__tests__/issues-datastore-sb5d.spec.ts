/**
 * SB-5D: the server's Shuffle datastore issue codes (and SB-1's shared-org one on a datastore block) are kept as the
 * server sent them, anchored to the block and its input, listed with their fixed text and code as text; like every
 * shuffle_* code they depend on the customer and alert sent with the check (isContextIssue).
 */
import type { IdentityNode } from "../playbookIdentity"
import type { PlaybookValidationIssue } from "@/types/playbooks.d"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import IssuesPanel from "../IssuesPanel.vue"
import { SHARED_ORG_TEXT } from "../shuffle"
import * as DS from "../shuffleDatastore"
import { isContextIssue, issueBasis, issueRowText, liveServerIssues, mergeIssues, parseServerIssues } from "../validationIssues"

vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { class: "icon-stub", "data-icon": p.name }) })
}))

/** The backend's FIXED_MESSAGES for each code (domain/validate.py: the fixed text and a full stop). */
const MESSAGES: Record<string, { message: string; input: string | null }> = {
	shuffle_datastore_needs_key: { message: `${DS.DATASTORE_NEEDS_KEY}.`, input: "key" },
	shuffle_datastore_key_invalid: { message: `${DS.DATASTORE_KEY_INVALID}.`, input: "key" },
	shuffle_datastore_key_underscore: { message: `${DS.DATASTORE_WRITE_KEY_INVALID}.`, input: "key" },
	shuffle_datastore_category_shape: { message: `${DS.DATASTORE_CATEGORY_SHAPE}.`, input: "category" },
	shuffle_datastore_category_restricted: { message: `${DS.DATASTORE_CATEGORY_RESTRICTED}.`, input: "category" },
	shuffle_datastore_category_invalid: { message: `${DS.DATASTORE_CATEGORY_INVALID}.`, input: "category" },
	shuffle_datastore_category_refused: { message: `${DS.DATASTORE_CATEGORY_REFUSED}.`, input: "category" },
	shuffle_datastore_value_invalid: {
		message: "A datastore value must be plain text or JSON of at most 64 KB, without control characters (tabs and line breaks are fine), Shuffle template syntax or anything secret-looking.",
		input: "value"
	},
	shuffle_datastore_too_many_blocks: { message: "A run may hold at most 20 Shuffle datastore blocks.", input: null },
	// SB-10: never a write under a secret-named key or category
	shuffle_datastore_secret_name: { message: `${DS.DATASTORE_SECRET_NAME}.`, input: "key" },
	// SB-9: a datastore read or write in a for-each
	shuffle_datastore_list_in_foreach: { message: DS.DATASTORE_LIST_IN_FOREACH_TEXT, input: "mode" },
	shuffle_datastore_foreach_too_many_items: { message: DS.DATASTORE_FOREACH_TOO_MANY_TEXT, input: null },
	shuffle_datastore_foreach_items_capped: { message: DS.DATASTORE_FOREACH_CAPPED_TEXT, input: null },
	shuffle_datastore_foreach_item_unused: { message: DS.DATASTORE_FOREACH_ITEM_UNUSED_TEXT, input: "key" },
	shuffle_org_shared: { message: `${SHARED_ORG_TEXT}.`, input: null }
}

const DEF = {
	type: "shuffle_datastore_write",
	inputs: [
		{ name: "key", label: "Key", required: true },
		{ name: "value", label: "Value", required: true },
		{ name: "category", label: "Category", required: false }
	]
}

function block(): IdentityNode {
	return { id: "wr", position: { x: 0, y: 0 }, data: { def: DEF, bindings: { key: "a_b", value: "x", category: "alerts" }, name: "remember_isolation" } }
}

function raw(): PlaybookValidationIssue[] {
	return Object.entries(MESSAGES).map(([code, m]) => ({ code, message: m.message, severity: "error", node_id: "wr", input: m.input }))
}

describe("the datastore issue codes (SB-5D)", () => {
	it("covers every datastore code the backend declares", () => {
		expect(Object.keys(MESSAGES).filter(c => c.startsWith("shuffle_datastore_")).sort()).toEqual([...DS.DATASTORE_ISSUE_CODES].sort())
	})

	it("keeps each one as the server sent it, its text never rewritten", () => {
		const parsed = parseServerIssues(raw())
		expect(parsed).toEqual(raw())
		for (const p of parsed) expect(issueRowText({ kind: "server", detail: p.message })).toBe(p.message)
	})

	it("depends on the customer and alert, like every shuffle_ code", () => {
		for (const code of Object.keys(MESSAGES)) expect(isContextIssue(code), code).toBe(true)
	})

	it("anchors each to the block and its input, and the panel lists the fixed text and code as text", () => {
		const nodes = [block()]
		const basis = issueBasis(nodes, [])
		const live = liveServerIssues({ source: "validate", issues: parseServerIssues(raw()), basis }, basis)
		const rows = mergeIssues([], live, nodes)
		expect(rows).toHaveLength(Object.keys(MESSAGES).length)
		expect(rows.find(r => r.code === "shuffle_datastore_key_underscore")?.inputLabel).toBe("Key")
		expect(rows.find(r => r.code === "shuffle_datastore_category_refused")?.inputLabel).toBe("Category")
		expect(rows.find(r => r.code === "shuffle_datastore_foreach_item_unused")?.inputLabel).toBe("Key")
		const w = mount(IssuesPanel, { props: { issues: rows, order: ["wr"] } })
		const codes = w.findAll("code.rb-issue-code").map(c => c.text())
		for (const code of Object.keys(MESSAGES)) expect(codes).toContain(code)
		for (const m of Object.values(MESSAGES)) expect(w.text()).toContain(m.message)
		expect(w.text()).toContain("Input: Category (category)")
	})

	it("shows a hostile message as text", () => {
		const nodes = [block()]
		const basis = issueBasis(nodes, [])
		const issues = parseServerIssues([{ code: "shuffle_datastore_key_invalid", message: "<b>bold</b>", severity: "error", node_id: "wr", input: "key" }])
		const rows = mergeIssues([], liveServerIssues({ source: "validate", issues, basis }, basis), nodes)
		const w = mount(IssuesPanel, { props: { issues: rows, order: ["wr"] } })
		expect(w.find("b").exists()).toBe(false)
		expect(w.text()).toContain("<b>bold</b>")
	})
})
