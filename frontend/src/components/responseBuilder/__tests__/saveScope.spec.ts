/**
 * D36: who a Save is for. Since R20 only an admin may save a shared playbook, so a non-admin's Save never defaults
 * to Shared and is never offered it; a non-admin on a shared or another analyst's playbook can't update in place.
 */
import { describe, expect, it } from "vitest"
import { canDeletePlaybook, canUpdateInPlace, initialSaveScope, scopeOptions, SHARED_SCOPE_LABEL } from "../saveScope"

describe("initialSaveScope", () => {
	const base = { current: null, isAdmin: false, loadedSaved: false, context: null, globalCodes: [] as string[] }

	it("a non-admin's new playbook takes the customer in context", () => {
		expect(initialSaveScope({ ...base, context: "acme", globalCodes: ["beta"] })).toBe("acme")
	})

	it("else the global filter's one customer", () => {
		expect(initialSaveScope({ ...base, globalCodes: ["beta"] })).toBe("beta")
	})

	it("else null (pick a customer), never '' (Shared)", () => {
		expect(initialSaveScope(base)).toBeNull()
		expect(initialSaveScope({ ...base, globalCodes: ["a", "b"] })).toBeNull()
		expect(initialSaveScope({ ...base, context: "  " })).toBeNull()
	})

	it("a scope already chosen wins", () => {
		expect(initialSaveScope({ ...base, current: "gamma", context: "acme" })).toBe("gamma")
	})

	it("an admin copying a loaded shared playbook keeps it shared (null)", () => {
		expect(initialSaveScope({ ...base, isAdmin: true, loadedSaved: true, context: "acme" })).toBeNull()
	})

	it("an admin's new playbook from an alert takes the alert's customer", () => {
		expect(initialSaveScope({ ...base, isAdmin: true, context: "acme" })).toBe("acme")
	})
})

describe("scopeOptions", () => {
	const customers = [
		{ label: "Acme (acme)", value: "acme" },
		{ label: "Beta (beta)", value: "beta" }
	]

	it("offers a non-admin no Shared option", () => {
		const opts = scopeOptions({ isAdmin: false, customers, extraCodes: [] })
		expect(opts).toEqual(customers)
		expect(opts.some(o => o.value === "")).toBe(false)
	})

	it("puts Shared first for an admin", () => {
		expect(scopeOptions({ isAdmin: true, customers, extraCodes: [] })[0]).toEqual({ label: SHARED_SCOPE_LABEL, value: "" })
	})

	it("adds each code in play the list lacks once, labelled by the code", () => {
		const opts = scopeOptions({ isAdmin: false, customers, extraCodes: ["acme", "zeta", null, undefined, "", "zeta"] })
		expect(opts.map(o => o.value)).toEqual(["acme", "beta", "zeta"])
		expect(opts[2]).toEqual({ label: "zeta", value: "zeta" })
	})
})

describe("canUpdateInPlace", () => {
	const saved = { isSaved: true, isAdmin: false, user: "ana", createdBy: "ana", storedScope: "acme" }

	it("an admin may update any saved playbook, a shared one included", () => {
		expect(canUpdateInPlace({ ...saved, isAdmin: true, createdBy: "bob", storedScope: null })).toBe(true)
	})

	it("an analyst may update their own customer-scoped playbook", () => {
		expect(canUpdateInPlace(saved)).toBe(true)
	})

	it("an analyst may not update their own shared playbook (R20)", () => {
		expect(canUpdateInPlace({ ...saved, storedScope: null })).toBe(false)
	})

	it("an analyst may not update another analyst's playbook", () => {
		expect(canUpdateInPlace({ ...saved, createdBy: "bob" })).toBe(false)
		expect(canUpdateInPlace({ ...saved, createdBy: null })).toBe(false)
	})

	it("new, a template or a reopened run never updates in place", () => {
		expect(canUpdateInPlace({ ...saved, isSaved: false })).toBe(false)
		expect(canUpdateInPlace({ ...saved, isSaved: false, isAdmin: true })).toBe(false)
	})
})

describe("initialSaveScope: an admin's explicit Shared pick", () => {
	const base = { current: null, isAdmin: false, loadedSaved: false, context: "acme", globalCodes: [] as string[] }

	it("an admin's \"\" stays Shared even with a customer in context", () => {
		expect(initialSaveScope({ ...base, isAdmin: true, current: "" })).toBeNull()
	})

	it("a non-admin's \"\" means nothing picked: the customer in context", () => {
		expect(initialSaveScope({ ...base, current: "" })).toBe("acme")
	})
})

describe("canDeletePlaybook", () => {
	it("an admin may delete any playbook", () => {
		expect(canDeletePlaybook({ isAdmin: true, user: "root", createdBy: "ana" })).toBe(true)
		expect(canDeletePlaybook({ isAdmin: true, user: "root", createdBy: null })).toBe(true)
	})

	it("anyone else only their own", () => {
		expect(canDeletePlaybook({ isAdmin: false, user: "ana", createdBy: "ana" })).toBe(true)
		expect(canDeletePlaybook({ isAdmin: false, user: "ana", createdBy: "bob" })).toBe(false)
		expect(canDeletePlaybook({ isAdmin: false, user: "ana", createdBy: null })).toBe(false)
		expect(canDeletePlaybook({ isAdmin: false, user: null, createdBy: null })).toBe(false)
	})
})
