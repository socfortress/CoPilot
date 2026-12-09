/**
 * An alert's investigation cards (talon-analyst AP-5, D106): read by `scope=alert` and the alert's
 * id, one approval card per card of that alert (on its alert's page), nothing of another alert or
 * a chat proposal; empty and refused lists say so; Refresh and another alert read again.
 */
import type { TalonAction } from "@/types/talonActions"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import TalonInvestigationCards from "../TalonInvestigationCards.vue"
import { axiosError, collectAction, investigationCard, listOf } from "./fixtures"

const listForAlert = vi.fn()

vi.mock("@/api", () => ({
	default: { talonActions: { listForAlert: (...a: unknown[]) => listForAlert(...a) } }
}))

const CardStub = defineComponent({
	name: "TalonApprovalCard",
	props: { approvalId: { type: String, required: true }, alertPage: { type: Boolean, default: false } },
	setup: props => () =>
		h("div", {
			"data-testid": "card-stub",
			"data-approval-id": props.approvalId,
			"data-alert-page": String(props.alertPage)
		})
})

function render(alertId = 840) {
	return mount(TalonInvestigationCards, {
		props: { alertId },
		global: { stubs: { TalonApprovalCard: CardStub } }
	})
}

function cards(wrapper: ReturnType<typeof render>) {
	return wrapper.findAll('[data-testid="card-stub"]').map(card => card.attributes("data-approval-id"))
}

enableAutoUnmount(afterEach)

describe("an alert's investigation cards", () => {
	beforeEach(() => {
		listForAlert.mockReset()
	})

	it("reads the alert's cards and shows each as an approval card on its alert's page", async () => {
		const rows: TalonAction[] = [
			investigationCard({ id: "c2" }),
			investigationCard({ id: "c1", state: "denied", talon_status: "denied", can_decide: false })
		]
		listForAlert.mockResolvedValue(listOf(rows))
		const wrapper = render()
		await flushPromises()
		expect(listForAlert).toHaveBeenCalledWith(840, expect.any(AbortSignal))
		expect(cards(wrapper)).toEqual(["c2", "c1"])
		expect(wrapper.findAll('[data-testid="card-stub"]').map(card => card.attributes("data-alert-page"))).toEqual([
			"true",
			"true"
		])
		expect(wrapper.find('[data-testid="talon-investigation-cards-empty"]').exists()).toBe(false)
	})

	it("only this alert's cards: never a chat proposal, another alert's card or a row without an id", async () => {
		listForAlert.mockResolvedValue(
			listOf([
				investigationCard({ id: "c1" }),
				collectAction({ id: "chat-1" }),
				investigationCard({ id: "other", alert_id: 841 }),
				investigationCard({ id: "c1" }),
				{ ...investigationCard(), id: 7 as unknown as string }
			])
		)
		const wrapper = render()
		await flushPromises()
		expect(cards(wrapper)).toEqual(["c1"])
	})

	it("none to decide says who decides them", async () => {
		listForAlert.mockResolvedValue(listOf([]))
		const wrapper = render()
		await flushPromises()
		expect(wrapper.get('[data-testid="talon-investigation-cards-empty"]').text()).toBe(
			"None for you to decide. An admin, or a responder assigned to the customer, decides an investigation's proposals."
		)
	})

	it("a refusal is shown as CoPilot's text; Refresh reads again", async () => {
		listForAlert.mockRejectedValueOnce(axiosError(400, { detail: "alert_id goes with scope=alert, and only with it" }))
		const wrapper = render()
		await flushPromises()
		expect(wrapper.get('[data-testid="talon-investigation-cards-error"]').text()).toBe(
			"alert_id goes with scope=alert, and only with it"
		)
		expect(wrapper.find('[data-testid="talon-investigation-cards-empty"]').exists()).toBe(false)

		listForAlert.mockResolvedValueOnce(listOf([investigationCard({ id: "c1" })]))
		await wrapper.get('[data-testid="talon-investigation-cards-refresh"]').trigger("click")
		await flushPromises()
		expect(listForAlert).toHaveBeenCalledTimes(2)
		expect(wrapper.find('[data-testid="talon-investigation-cards-error"]').exists()).toBe(false)
		expect(cards(wrapper)).toEqual(["c1"])
	})

	it("another alert reads its own cards, and drops the first alert's", async () => {
		listForAlert.mockResolvedValueOnce(listOf([investigationCard({ id: "c1" })]))
		const wrapper = render()
		await flushPromises()
		expect(cards(wrapper)).toEqual(["c1"])

		listForAlert.mockResolvedValueOnce(listOf([investigationCard({ id: "c9", alert_id: 900 })]))
		await wrapper.setProps({ alertId: 900 })
		await flushPromises()
		expect(listForAlert).toHaveBeenLastCalledWith(900, expect.any(AbortSignal))
		expect(cards(wrapper)).toEqual(["c9"])
	})
})
