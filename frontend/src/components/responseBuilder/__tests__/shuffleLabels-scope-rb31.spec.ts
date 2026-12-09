/**
 * RB-31: the names behind a Shuffle block's ids are one customer's. They read only while the builder lists that
 * customer's Shuffle (the scope useCatalog registers); naming them for another customer forgets the previous one's;
 * forgetting a customer (unavailable or shared) and clearing (logout, user change) leave none. The references that
 * carry no customer data (a category, an action label, a `name:` ref) read as before.
 */
import { afterEach, describe, expect, it } from "vitest"
import {
	clearShuffleLabels,
	forgetShuffleLabels,
	rememberShuffleLabels,
	rememberShuffleWorkflowName,
	setShuffleLabelScope,
	shuffleValueLabel,
	shuffleWorkflowName
} from "../shuffleLabels"

afterEach(() => {
	setShuffleLabelScope(null)
	clearShuffleLabels()
})

function acme() {
	rememberShuffleLabels("acme", "app-1", "OpenCTI", [{ id: "cred-1", label: "Acme prod key" }])
	rememberShuffleWorkflowName("acme", "wf-1", "Contain host")
}

describe("shuffle labels per customer (RB-31)", () => {
	it("reads a customer's names only while that customer is listed", () => {
		let listed: string | null = "acme"
		setShuffleLabelScope(() => listed)
		acme()
		expect(shuffleValueLabel("app_id", "app-1")).toBe("OpenCTI")
		expect(shuffleValueLabel("credential_id", "cred-1")).toBe("Acme prod key")
		expect(shuffleWorkflowName("wf-1")).toBe("Contain host")
		listed = "globex"
		expect(shuffleValueLabel("app_id", "app-1")).toBeNull()
		expect(shuffleValueLabel("credential_id", "cred-1")).toBeNull()
		expect(shuffleWorkflowName("wf-1")).toBeNull()
		listed = null
		expect(shuffleValueLabel("credential_id", "cred-1")).toBeNull()
		listed = "acme"
		expect(shuffleValueLabel("credential_id", "cred-1")).toBe("Acme prod key")
	})

	it("naming another customer's apps forgets the previous customer's", () => {
		let listed: string | null = "acme"
		setShuffleLabelScope(() => listed)
		acme()
		rememberShuffleLabels("globex", "app-2", "CrowdStrike", [])
		listed = "globex"
		expect(shuffleValueLabel("app_id", "app-2")).toBe("CrowdStrike")
		expect(shuffleValueLabel("credential_id", "cred-1")).toBeNull()
		listed = "acme"
		// acme's names are gone for good: they are read again with acme's catalogue
		expect(shuffleValueLabel("app_id", "app-1")).toBeNull()
		expect(shuffleWorkflowName("wf-1")).toBeNull()
	})

	it("forgetting a customer drops its names; forgetting another customer drops nothing", () => {
		setShuffleLabelScope(() => "acme")
		acme()
		forgetShuffleLabels("globex")
		expect(shuffleValueLabel("app_id", "app-1")).toBe("OpenCTI")
		forgetShuffleLabels("acme")
		expect(shuffleValueLabel("app_id", "app-1")).toBeNull()
		expect(shuffleWorkflowName("wf-1")).toBeNull()
	})

	it("clearing drops every name", () => {
		setShuffleLabelScope(() => "acme")
		acme()
		clearShuffleLabels()
		expect(shuffleValueLabel("app_id", "app-1")).toBeNull()
		expect(shuffleValueLabel("credential_id", "cred-1")).toBeNull()
		expect(shuffleWorkflowName("wf-1")).toBeNull()
	})

	it("reads unscoped while no scope is registered (pure tests)", () => {
		acme()
		expect(shuffleValueLabel("app_id", "app-1")).toBe("OpenCTI")
	})

	it("category, action-label and name refs carry no customer data and read whatever is listed", () => {
		setShuffleLabelScope(() => "globex")
		acme()
		expect(shuffleValueLabel("app_id", "category:EDR")).toBe("Any EDR (this customer's chosen tool, matched at launch)")
		expect(shuffleValueLabel("action", "label:Isolate host")).toBe("Isolate host (the chosen tool's action with this label, matched at launch)")
		expect(shuffleValueLabel("app_id", "name:IRIS_v2")).toBe("IRIS_v2 (matched in the customer's Shuffle at launch)")
	})
})
