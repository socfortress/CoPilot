import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, provide } from "vue"
import AlertCardCustomer from "../card/AlertCardCustomer.vue"
import { ALERTS_FILTER_BY_CUSTOMER } from "../card/customer"

/**
 * The alert card's customer popover is a contact card: avatar, name and code, type and provisioning, then
 * only the contact, phone and place the record fills; "Alerts of <code>" filters the alerts list in place.
 */

const getCustomers = vi.fn()
vi.mock("@/api", () => ({ default: { customers: { getCustomers: (...args: unknown[]) => getCustomers(...args) } } }))
vi.mock("vue-router", () => ({ useRouter: () => ({ push: vi.fn() }) }))
vi.mock("@/composables/useNavigation", () => ({
	useNavigation: () => ({ routeCustomer: () => ({ navigate: vi.fn(), href: () => "/" }) })
}))

const customer = {
	customer_code: "globex",
	customer_name: "Globex Retail",
	contact_first_name: "Laura",
	contact_last_name: "Conti",
	phone: "+39 02 1234 5678",
	city: "Milan",
	country: "IT",
	customer_type: "Managed",
	is_provisioned: true,
	logo_file: ""
}

function mountCell(code: string, filter = vi.fn()) {
	return mount(
		defineComponent({
			setup() {
				provide(ALERTS_FILTER_BY_CUSTOMER, filter)
				return () => h(AlertCardCustomer, { customerCode: code })
			}
		}),
		{ attachTo: document.body, global: { stubs: { CustomerDetailsModal: true } } }
	)
}

const panel = () => document.querySelector('[data-testid="alert-card-customer-panel"]')

describe("alertCardCustomer", () => {
	it("shows the contact card the record fills, read once per customer", async () => {
		getCustomers.mockResolvedValue({ data: { success: true, customer } })
		const wrapper = mountCell("globex")
		await wrapper.get('[data-testid="alert-card-customer"]').trigger("click")
		await flushPromises()

		const text = panel()?.textContent ?? ""
		for (const part of ["Globex Retail", "#globex", "Managed", "Provisioned", "Laura Conti", "+39 02 1234 5678", "Milan, IT"]) {
			expect(text).toContain(part)
		}
		expect(getCustomers).toHaveBeenCalledWith({ code: "globex" })
		wrapper.unmount()
	})

	it("leaves out the rows the record doesn't fill", async () => {
		getCustomers.mockResolvedValue({
			data: { success: true, customer: { ...customer, customer_code: "acme", contact_first_name: null, contact_last_name: null, phone: "", city: "", country: "" } }
		})
		const wrapper = mountCell("acme")
		await wrapper.get('[data-testid="alert-card-customer"]').trigger("click")
		await flushPromises()

		expect(panel()?.querySelectorAll(".customer-detail").length).toBe(0)
		wrapper.unmount()
	})

	it("filters the alerts list by the customer, in place", async () => {
		getCustomers.mockResolvedValue({ data: { success: true, customer } })
		const filter = vi.fn()
		const wrapper = mountCell("globex", filter)
		await wrapper.get('[data-testid="alert-card-customer"]').trigger("click")
		await flushPromises()

		;(document.querySelector('[data-testid="alert-card-customer-alerts"]') as HTMLElement).click()
		expect(filter).toHaveBeenCalledWith("globex")
		wrapper.unmount()
	})
})
