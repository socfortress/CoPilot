import type { RouteRecordRaw } from "vue-router"
import type { Alert } from "@/types/incidentManagement/alerts"
import { flushPromises, mount } from "@vue/test-utils"
import { createPinia } from "pinia"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { createMemoryHistory, createRouter } from "vue-router"
import { ubaRoutes } from "@/router/routes/uba"
import AlertUbaLink from "../AlertUbaLink.vue"

const getAlertContext = vi.fn()
const getAlert = vi.fn()

vi.mock("@/api", () => ({
	default: {
		incidentManagement: { alerts: { getAlertContext: (...a: unknown[]) => getAlertContext(...a) } },
		uba: { getAlert: (...a: unknown[]) => getAlert(...a) }
	}
}))

const UBA_CONTEXT = {
	uba_alert_id: "72cdf138-8f0a-57c6-a066-6832e03dfc98",
	uba_entity_key: "windows-demo\\jdoe",
	uba_entity_name: "WINDOWS-DEMO\\jdoe"
}

const PAINT_SCORE = {
	prior_risk: 221.58,
	added_points: 20,
	opening_risk: 241.58,
	trigger_rule_id: "wazuh:23505",
	top_contributors: []
}

function alertOf(source: string): Alert {
	return {
		id: 6647,
		source,
		customer_code: "ACME",
		assets: [{ id: 1, asset_name: "demo-host", index_id: "document-1", alert_context_id: 326 }]
	} as unknown as Alert
}

async function render(source = "uba", alert = alertOf(source)) {
	const router = createRouter({
		history: createMemoryHistory(),
		routes: [
			...(ubaRoutes.map(r => (r.redirect ? r : { ...r, component: { render: () => null } })) as RouteRecordRaw[]),
			{ path: "/", component: { render: () => null } }
		]
	})
	await router.push("/")
	const wrapper = mount(AlertUbaLink, { props: { alert }, global: { plugins: [router, createPinia()] } })
	await flushPromises()
	return { wrapper, router }
}

describe("alertUbaLink", () => {
	beforeEach(() => {
		getAlertContext
			.mockReset()
			.mockResolvedValue({ data: { success: true, alert_context: { context: UBA_CONTEXT } } })
		getAlert.mockReset().mockResolvedValue({
			data: { alert: { id: UBA_CONTEXT.uba_alert_id, tenant_id: "ACME", opening_score: null } }
		})
	})

	it("links the UBA alert and the entity to their pages", async () => {
		const { wrapper } = await render()
		expect(getAlertContext).toHaveBeenCalledWith(326, expect.any(AbortSignal))
		expect(wrapper.find("[data-testid=uba-opening-score]").exists()).toBe(false)
		expect(wrapper.get("[data-testid=alert-uba-alert-link]").attributes("href")).toBe(
			"/uba/ACME/alerts/72cdf138-8f0a-57c6-a066-6832e03dfc98"
		)
		const entity = wrapper.get("[data-testid=alert-uba-entity-link]")
		expect(entity.attributes("href")).toBe("/uba/ACME/entities/windows-demo%5Cjdoe")
		expect(entity.text()).toContain("WINDOWS-DEMO\\jdoe")
	})

	it("navigates in the app on a plain click and leaves a modified click to the browser", async () => {
		const { wrapper, router } = await render()
		await wrapper.get("[data-testid=alert-uba-alert-link]").trigger("click", { metaKey: true })
		await flushPromises()
		expect(router.currentRoute.value.path).toBe("/")
		await wrapper.get("[data-testid=alert-uba-entity-link]").trigger("click")
		await flushPromises()
		expect(router.currentRoute.value.name).toBe("UbaEntity")
		expect(router.currentRoute.value.params.entityKey).toBe("windows-demo\\jdoe")
	})

	it("stays out of alerts from other sources", async () => {
		const { wrapper } = await render("wazuh")
		expect(getAlertContext).not.toHaveBeenCalled()
		expect(getAlert).not.toHaveBeenCalled()
		expect(wrapper.find("[data-testid=alert-uba-alert-link]").exists()).toBe(false)
	})

	it.each([
		{ title: "PowerShell policy check", risk: 209.65, ruleId: "wazuh:92205" },
		{ title: "scheduled Autoruns inventory", risk: 251.6, ruleId: "wazuh:100051" }
	])("shows that $title added zero directly on the incident", async ({ risk, ruleId }) => {
		const score = {
			prior_risk: risk,
			added_points: 0,
			opening_risk: risk,
			trigger_rule_id: ruleId,
			top_contributors: [{ rule_id: "process.first_seen_on_host", points: 80.02, evidence: [] }]
		}
		getAlertContext.mockResolvedValue({
			data: {
				success: true,
				alert_context: {
					context: { ...UBA_CONTEXT, uba_opening_score: JSON.stringify(score) }
				}
			}
		})
		const { wrapper } = await render()
		const panel = wrapper.get("[data-testid=uba-opening-score]")
		expect(panel.findAll("dd").map(item => item.text())).toEqual([String(risk), "0", String(risk)])
		expect(panel.text()).toContain(ruleId)
		expect(panel.text()).toContain("80.02 pts")
		expect(getAlert).toHaveBeenCalledWith("ACME", UBA_CONTEXT.uba_alert_id, expect.any(AbortSignal))
	})

	it("looks up the exact opening when an existing source mapping omits the breakdown", async () => {
		getAlert.mockResolvedValue({
			data: {
				alert: {
					id: UBA_CONTEXT.uba_alert_id,
					tenant_id: "ACME",
					opening_score: PAINT_SCORE
				}
			}
		})
		const { wrapper } = await render()
		expect(getAlert).toHaveBeenCalledWith("ACME", UBA_CONTEXT.uba_alert_id, expect.any(AbortSignal))
		expect(
			wrapper
				.get("[data-testid=uba-opening-score]")
				.findAll("dd")
				.map(item => item.text())
		).toEqual(["221.58", "20", "241.58"])
	})

	it.each([
		{ id: "other-opening", tenant_id: "ACME" },
		{ id: UBA_CONTEXT.uba_alert_id, tenant_id: "other-tenant" },
		{ id: UBA_CONTEXT.uba_alert_id, tenant_id: "ACME", copilot_alert_id: 6648 }
	])("ignores fallback data for a different opening, tenant or incident", async identity => {
		getAlert.mockResolvedValue({ data: { alert: { ...identity, opening_score: PAINT_SCORE } } })
		const { wrapper } = await render()
		expect(wrapper.find("[data-testid=uba-opening-score]").exists()).toBe(false)
		expect(wrapper.find("[data-testid=uba-opening-verdict]").exists()).toBe(false)
	})

	it("refreshes the saved opening verdict independently of the other opening on the incident", async () => {
		const alert = alertOf("uba")
		alert.assets.push({ ...alert.assets[0], id: 2, alert_context_id: 327 })
		getAlertContext.mockImplementation(async (id: number) => ({
			data: { success: true, alert_context: { context: { uba_alert_id: `opening-${id}` } } }
		}))
		const verdicts: Record<string, string | null> = { "opening-326": null, "opening-327": null }
		getAlert.mockImplementation(async (tenant: string, id: string) => ({
			data: { alert: { tenant_id: tenant, id, verdict: verdicts[id] } }
		}))
		const { wrapper } = await render("uba", alert)
		await wrapper.get("select").setValue("327")
		await flushPromises()
		verdicts["opening-327"] = "FALSE_POSITIVE"
		await wrapper.setProps({ feedbackRevision: 1 })
		await flushPromises()
		expect(wrapper.get("[data-testid=uba-opening-verdict]").text()).toContain("False positive")
		await wrapper.get("select").setValue("326")
		await flushPromises()
		expect(wrapper.get("[data-testid=uba-opening-verdict]").text()).toContain("Not triaged")
	})

	it("keeps the selected merged opening and its score together across a slow lookup", async () => {
		const alert = alertOf("uba")
		alert.assets[0].index_name = "wazuh_acme_1"
		// Document IDs are local to each index. Both openings also have the same asset name.
		alert.assets.push({ ...alert.assets[0], id: 2, alert_context_id: 327, index_name: "wazuh_acme_2" })
		const laterId = "3fad5eab-3584-43e4-9995-57228f680343"
		const laterScore = {
			prior_risk: 194.5,
			added_points: 10,
			opening_risk: 204.5,
			trigger_rule_id: "auth.new_country",
			top_contributors: []
		}
		getAlertContext.mockImplementation((id: number) =>
			Promise.resolve({
				data: {
					success: true,
					alert_context: {
						context:
							id === 326
								? UBA_CONTEXT
								: {
										...UBA_CONTEXT,
										uba_alert_id: laterId,
										uba_opening_score: JSON.stringify(laterScore)
									}
					}
				}
			})
		)
		let finishLookup!: (value: unknown) => void
		getAlert.mockImplementationOnce(
			() =>
				new Promise(resolve => {
					finishLookup = resolve
				})
		)
		const { wrapper } = await render("uba", alert)
		const selector = wrapper.get("select")
		expect(selector.findAll("option").map(option => option.text())).toEqual([
			"demo-host · wazuh_acme_1/document-1",
			"demo-host · wazuh_acme_2/document-1"
		])
		await selector.setValue("327")
		await flushPromises()
		finishLookup({
			data: {
				alert: {
					id: UBA_CONTEXT.uba_alert_id,
					tenant_id: "ACME",
					opening_score: { ...laterScore, added_points: 0 }
				}
			}
		})
		await flushPromises()
		expect(wrapper.get("[data-testid=alert-uba-alert-link]").attributes("href")).toContain(laterId)
		expect(
			wrapper
				.get("[data-testid=uba-opening-score]")
				.findAll("dd")
				.map(item => item.text())
		).toEqual(["194.5", "10", "204.5"])
		await selector.setValue("326")
		await flushPromises()
		expect(wrapper.get("[data-testid=alert-uba-alert-link]").attributes("href")).toContain(UBA_CONTEXT.uba_alert_id)
		expect(wrapper.find("[data-testid=uba-opening-score]").exists()).toBe(false)
	})
})
