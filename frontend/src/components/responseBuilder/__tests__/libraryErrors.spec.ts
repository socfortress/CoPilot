/**
 * D36: R20's 409 in_use, parsed strictly (a malformed parent dropped, the hidden count clamped), and the delete
 * confirmation that names the playbook and how many playbooks use it.
 */
import { describe, expect, it } from "vitest"
import { askWhom, deleteConfirmText, inUseFromError, inUseNote } from "../libraryErrors"

function err(status: number, data: unknown) {
	return { response: { status, data } }
}

const BODY = {
	success: false,
	message: "This playbook is used as a sub-playbook by 3 saved playbooks. Remove it from them, or ask their creator or an admin to, before deleting it.",
	code: "in_use",
	parents: [
		{ id: "4", name: "Phishing triage", created_by: "alice", can_edit: false },
		{ id: "5", name: "Mine", created_by: "ana", can_edit: true }
	],
	hidden_parents: 1
}

describe("inUseFromError", () => {
	it("parses R20's 409 body", () => {
		expect(inUseFromError(err(409, BODY))).toEqual({
			message: BODY.message,
			parents: BODY.parents,
			hidden: 1
		})
	})

	it("is null for anything else", () => {
		expect(inUseFromError(err(409, { success: false, message: "conflict" }))).toBeNull()
		expect(inUseFromError(err(403, { ...BODY }))).toBeNull()
		expect(inUseFromError(err(409, { ...BODY, parents: "nope" }))).toBeNull()
		expect(inUseFromError(new Error("Network Error"))).toBeNull()
		expect(inUseFromError(null)).toBeNull()
		expect(inUseFromError({ response: { status: 409 } })).toBeNull()
	})

	it("drops a parent missing its id or name and reads a missing can_edit as false", () => {
		const info = inUseFromError(
			err(409, {
				...BODY,
				parents: [{ name: "no id" }, { id: "6" }, { id: "7", name: "kept", created_by: 3 }, "junk", null]
			})
		)
		expect(info?.parents).toEqual([{ id: "7", name: "kept", created_by: null, can_edit: false }])
	})

	it("clamps hidden_parents to a whole number of at least 0", () => {
		expect(inUseFromError(err(409, { ...BODY, hidden_parents: -2 }))?.hidden).toBe(0)
		expect(inUseFromError(err(409, { ...BODY, hidden_parents: "3" }))?.hidden).toBe(0)
		expect(inUseFromError(err(409, { ...BODY, hidden_parents: 2.7 }))?.hidden).toBe(2)
	})

	it("keeps the server's message verbatim, with a fixed text only when it is missing", () => {
		expect(inUseFromError(err(409, { ...BODY, message: "" }))?.message).toContain("Nothing was changed")
	})
})

describe("deleteConfirmText", () => {
	it("names the playbook (hidden characters marked) and how many use it", () => {
		const t = deleteConfirmText("Triage‮exe", 2)
		expect(t).toContain("Delete “Triage⟨U+202E⟩exe”?")
		expect(t).toContain("used as a sub-playbook by 2 saved playbooks")
		expect(t.endsWith("This cannot be undone.")).toBe(true)
	})

	it("says nothing about use at 0", () => {
		expect(deleteConfirmText("Solo", 0)).toBe("Delete “Solo”? This cannot be undone.")
	})

	it("one parent reads in the singular", () => {
		expect(deleteConfirmText("Solo", 1)).toContain("by 1 saved playbook:")
	})
})

describe("askWhom", () => {
	it("says the caller can edit it, or whom to ask", () => {
		expect(askWhom({ id: "1", name: "x", created_by: "alice", can_edit: false })).toBe("Ask alice or an admin")
		expect(askWhom({ id: "1", name: "x", created_by: null, can_edit: false })).toBe("Ask its creator or an admin")
		expect(askWhom({ id: "1", name: "x", created_by: "ana", can_edit: true })).toBe("You can edit it")
	})
})

describe("inUseNote", () => {
	it("a refused delete changed nothing", () => {
		expect(inUseNote("delete", "acme")).toBe("Nothing was deleted.")
	})

	it("a refused move: nothing saved, the customer it keeps, the ways forward", () => {
		expect(inUseNote("move", "acme")).toBe(
			"Nothing was saved: the playbook keeps customer acme. Set the customer back in Settings to save your changes, or use Save as copy."
		)
	})

	it("a move with no stored customer, and hidden characters in the code marked", () => {
		expect(inUseNote("move", null)).toContain("keeps its current scope")
		expect(inUseNote("move", "a‮b")).toContain("customer a⟨U+202E⟩b")
	})
})
