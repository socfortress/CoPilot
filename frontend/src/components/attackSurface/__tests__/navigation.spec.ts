/**
 * The Attack Surface page's place in the URL (#1468): one drawer at a time, the default tab left out, and the
 * certificate filter kept only on the services.
 */
import { describe, expect, it } from "vitest"
import { CUSTOMER_KEYS, isTab, positiveId, withDrawer, withoutDrawers, withTab } from "../navigation"

describe("the page's URL", () => {
	it("knows its tabs", () => {
		expect(isTab("exposures")).toBe(true)
		expect(isTab("settings")).toBe(false)
		expect(isTab(["assets"])).toBe(false)
	})

	it("reads an id only as a whole number above zero", () => {
		expect(positiveId("12")).toBe(12)
		for (const raw of ["0", "-1", "1.5", "abc", "1e3", "", "1234567890123456", undefined, null, ["3"]]) {
			expect(positiveId(raw)).toBeNull()
		}
	})

	it("opens one drawer, closing another, and closes them all", () => {
		const query = { customer: "ACME", tab: "services", asset: "4" }
		expect(withDrawer(query, "service", 9)).toEqual({ customer: "ACME", tab: "services", service: "9" })
		expect(withoutDrawers({ ...query, scan: "2" })).toEqual({ customer: "ACME", tab: "services" })
	})

	it("leaves the default tab out, and the certificate filter off every tab but the services", () => {
		const query = { customer: "ACME", tab: "services", certificate: "abc", service: "9" }
		expect(withTab(query, "assets")).toEqual({ customer: "ACME" })
		expect(withTab(query, "exposures", { q: "rdp" })).toEqual({ customer: "ACME", tab: "exposures", q: "rdp" })
		expect(withTab({ customer: "ACME" }, "services", { certificate: "def" })).toEqual({
			customer: "ACME",
			tab: "services",
			certificate: "def"
		})
	})

	it("drops every key of the customer's view on the way back to every customer", () => {
		expect(CUSTOMER_KEYS).toEqual(expect.arrayContaining(["customer", "tab", "certificate", "asset", "service", "scan"]))
	})
})
