/** Vulnerability CSV reports by asset criticality and EPSS (#1424): what the form asks for, and the card shows. */
import type { VueWrapper } from "@vue/test-utils"
import { flushPromises } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { mountWithRouter } from "@/components/common/__tests__/modal-page-harness"
import GenerateReportForm from "../GenerateReportForm.vue"
import VulnerabilityReportCard from "../VulnerabilityReportCard.vue"

const generate = vi.hoisted(() => vi.fn())

vi.mock("@/api", () => ({ default: { vulnerabilities: { generateReportBackground: generate } } }))
vi.mock("naive-ui", async importOriginal => {
	const { stubOverlays } = await import("@/components/common/__tests__/modal-page-stubs")
	return stubOverlays(await importOriginal<Record<string, unknown>>())
})
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({
		applyGlobalCustomerPrefill: (field: string, form: Record<string, unknown>) => (form[field] = "ACME")
	})
}))

beforeEach(() => {
	generate.mockReset().mockResolvedValue({ data: { success: true, message: "queued", report_id: 4 } })
})

describe("the form", () => {
	async function form() {
		const { wrapper } = await mountWithRouter(GenerateReportForm, {
			customersOptions: [{ label: "Acme (ACME)", value: "ACME" }]
		})
		return {
			wrapper,
			async pick(field: string, value: unknown) {
				const select = wrapper.getComponent(`[data-testid=vulnerability-report-${field}]`) as VueWrapper
				select.vm.$emit("update:value", value)
				await flushPromises()
			},
			async submit() {
				await wrapper
					.findAll("button")
					.find(button => button.text() === "Generate Report")
					?.trigger("click")
				await flushPromises()
				return generate.mock.lastCall?.[0]
			}
		}
	}

	it("asks for every finding in EPSS order, with the scores", async () => {
		const { wrapper, submit } = await form()
		expect(await submit()).toEqual({ customer_code: "ACME", sort_by: "epss", include_epss: true })
		expect(wrapper.emitted("generated")).toEqual([[4]])
	})

	it("narrows it by criticality and score, and says what a criticality filter leaves out", async () => {
		const { wrapper, pick, submit } = await form()
		const hint = "Agents with no criticality set are left out"
		expect(wrapper.text()).not.toContain(hint)

		await pick("criticality", ["Critical"])
		expect(wrapper.text()).toContain(hint)
		await pick("criticality", ["Critical", "not_set"])
		expect(wrapper.text()).not.toContain(hint)

		await pick("epss", 0.1)
		await pick("sort", "criticality")
		expect(await submit()).toEqual({
			customer_code: "ACME",
			criticality: ["Critical", "not_set"],
			epss_min: 0.1,
			sort_by: "criticality",
			include_epss: true
		})
	})
})

it("shows on a report's card what it was narrowed to", async () => {
	const report = {
		id: 4,
		report_name: "weekly",
		customer_code: "ACME",
		file_name: "weekly.csv",
		file_size: 10,
		generated_at: "2026-12-06T10:00:00",
		total_vulnerabilities: 30,
		status: "completed"
	}
	const filters = async (filters_applied: Record<string, unknown>) => {
		const { wrapper } = await mountWithRouter(VulnerabilityReportCard, { report: { ...report, filters_applied } })
		return wrapper.find("[data-testid=vulnerability-report-filters]")
	}

	expect((await filters({ criticality: ["Critical", "High"], epss_min: 0.1, sort_by: "epss" })).text()).toBe(
		"Asset criticalityCritical, HighEPSS at least10%"
	)
	expect((await filters({ sort_by: "detected_at", include_epss: false })).exists()).toBe(false)
})
