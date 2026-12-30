import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import Customers from "../Customers.vue"

/**
 * The default provisioning settings decide what every customer's agent install command downloads, so only an
 * admin may change them. CoPilot refuses anyone else; the page doesn't offer it to them either.
 */

const auth = vi.hoisted(() => ({ isAdmin: false }))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => auth }))
vi.mock("vue-router", () => ({ useRoute: () => ({ query: {} }) }))
vi.mock("@/composables/useNavigation", () => ({ useNavigation: () => ({ routeCustomer: vi.fn() }) }))
vi.mock("@/composables/useSearchDialog", () => ({ useSearchDialog: () => ({ registerAddCustomer: () => vi.fn() }) }))
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({ isFiltering: false, globalCustomerCodes: [] })
}))
vi.mock("@/components/customers/CustomersList.vue", () => ({ default: { template: "<div><slot /></div>" } }))
vi.mock("@/components/customers/CustomerCreationButton.vue", () => ({ default: { template: "<button>Add</button>" } }))
vi.mock("@/components/customers/provision/CustomerDefaultSettingsButton.vue", () => ({
	default: { template: "<button>Default Settings</button>" }
}))

describe("the customers page's Default Settings", () => {
	it.each([
		["is there for an admin", true, "AddDefault Settings"],
		["isn't there for an analyst", false, "Add"]
	])("%s", (_what, isAdmin, buttons) => {
		auth.isAdmin = isAdmin
		const wrapper = mount(Customers)
		const shown = wrapper.findAll("button").map(button => button.text())
		expect(shown.sort().join("")).toBe(buttons)
	})
})
