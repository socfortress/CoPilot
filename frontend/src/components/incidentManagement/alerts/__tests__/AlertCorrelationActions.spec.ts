/**
 * The Correlation tab's "Create case": it creates a case from the viewed alert, links the incident's other alerts
 * to it, then opens the new case. The route helper returns an EntityRoute, which has to be followed with
 * navigate(): handed to router.push, vue-router reads it as the current page and the analyst stays on the alert.
 */
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import AlertCorrelationActions from "../AlertCorrelationActions.vue"

const createCaseFromAlert = vi.hoisted(() => vi.fn())
const multiLinkCase = vi.hoisted(() => vi.fn())
const message = vi.hoisted(() => ({ success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn() }))
const dialog = vi.hoisted(() => ({ info: vi.fn() }))
const navigate = vi.hoisted(() => vi.fn())
const routeIncidentManagementCases = vi.hoisted(() => vi.fn())

vi.mock("@/api", () => ({
	default: { incidentManagement: { cases: { createCaseFromAlert, multiLinkCase } } }
}))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message,
	useDialog: () => dialog
}))
vi.mock("@/stores/auth", () => ({ useAuthStore: () => ({ userName: "analyst" }) }))
vi.mock("@/composables/useNavigation", () => ({ useNavigation: () => ({ routeIncidentManagementCases }) }))
vi.mock("@/components/common/Icon.vue", () => ({ default: { props: ["name"], template: "<i :data-icon='name' />" } }))

enableAutoUnmount(afterEach)

async function createCase(alertIds: number[]) {
	const wrapper = mount(AlertCorrelationActions, {
		props: { alertIds, customerCode: "ACME", primaryAlertId: alertIds[0] }
	})
	const button = wrapper.findAll("button").find(b => b.text().startsWith("Create case"))
	if (!button) throw new Error("no Create case button")
	await button.trigger("click")
	expect(dialog.info).toHaveBeenCalledTimes(1)
	await dialog.info.mock.calls[0][0].onPositiveClick()
	await flushPromises()
	return wrapper
}

describe("creating a case from a correlated incident", () => {
	beforeEach(() => {
		vi.clearAllMocks()
		routeIncidentManagementCases.mockImplementation(() => ({ navigate }))
		createCaseFromAlert.mockResolvedValue({ data: { success: true, case_alert_link: { case_id: 42 } } })
		multiLinkCase.mockResolvedValue({ data: { success: true } })
	})

	it("links the other alerts and opens the new case", async () => {
		const wrapper = await createCase([7, 8, 9])

		expect(createCaseFromAlert).toHaveBeenCalledWith(7)
		expect(multiLinkCase).toHaveBeenCalledWith([8, 9], 42)
		expect(routeIncidentManagementCases).toHaveBeenCalledWith(42)
		expect(navigate).toHaveBeenCalledTimes(1)
		expect(message.error).not.toHaveBeenCalled()
		expect(message.success).toHaveBeenCalledWith("Case #42 created from 3 alerts")
		expect(wrapper.emitted("updated")).toHaveLength(1)
	})

	it("opens the case it created from a one-alert incident without linking anything", async () => {
		await createCase([7])

		expect(multiLinkCase).not.toHaveBeenCalled()
		expect(navigate).toHaveBeenCalledTimes(1)
	})

	it("stays put when the case wasn't created", async () => {
		createCaseFromAlert.mockResolvedValue({ data: { success: false, message: "No" } })

		await createCase([7, 8])

		expect(message.warning).toHaveBeenCalledWith("No")
		expect(navigate).not.toHaveBeenCalled()
	})
})
