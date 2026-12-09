/** Vulnerability CSV reports by asset criticality, EPSS (#1424) and tag (#1434): what the form asks for, and the card shows. */
import type { NSelect } from "naive-ui"
import { flushPromises } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { mountWithRouter } from "@/components/common/__tests__/modal-page-harness"
import GenerateReportForm from "../GenerateReportForm.vue"
import VulnerabilityReportCard from "../VulnerabilityReportCard.vue"

const generate = vi.hoisted(() => vi.fn())
const assetOptions = vi.hoisted(() => vi.fn())

vi.mock("@/api", () => ({
	default: {
		vulnerabilities: { generateReportBackground: generate },
		agents: { getAssetContextOptions: assetOptions }
	}
}))
vi.mock("naive-ui", async importOriginal => {
	const { stubOverlays } = await import("@/components/common/__tests__/modal-page-stubs")
	return stubOverlays(await importOriginal<Record<string, unknown>>())
})
vi.mock("@/composables/useGlobalCustomerFilter", () => ({
	useGlobalCustomerFilter: () => ({
		applyGlobalCustomerPrefill: (field: string, form: Record<string, unknown>) => (form[field] = "ACME")
	})
}))

/** A customer's tags: the ones people added and the automatic ones. */
const TAGS: Record<
	string,
	{ tags: { key: string; values: string[] }[]; automatic_tags: { key: string; values: string[] }[] }
> = {
	ACME: { tags: [{ key: "pci", values: [] }], automatic_tags: [{ key: "web-server", values: ["IIS"] }] },
	GLOBEX: { tags: [{ key: "PCI", values: [] }], automatic_tags: [] }
}

beforeEach(() => {
	generate.mockReset().mockResolvedValue({ data: { success: true, message: "queued", report_id: 4 } })
	assetOptions
		.mockReset()
		.mockImplementation(async ([code]: string[]) => ({ data: { success: true, ...TAGS[code] } }))
})

describe("the form", () => {
	async function form() {
		const { wrapper } = await mountWithRouter(GenerateReportForm, {
			customersOptions: [
				{ label: "Acme (ACME)", value: "ACME" },
				{ label: "Globex (GLOBEX)", value: "GLOBEX" }
			]
		})
		await flushPromises()
		const select = (field: string) =>
			wrapper.getComponent<typeof NSelect>(`[data-testid=vulnerability-report-${field}]`)
		return {
			wrapper,
			select,
			async pick(field: string, value: unknown) {
				select(field).vm.$emit("update:value", value)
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
		expect(await submit()).toEqual({
			customer_code: "ACME",
			sort_by: "epss",
			include_epss: true,
			include_tags: true
		})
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
			include_epss: true,
			include_tags: true
		})
	})

	it("leaves the SOC's tags out of a report for the customer", async () => {
		const { wrapper, pick, submit } = await form()
		expect(wrapper.text()).toContain("The Customer Portal never shows tags")
		await pick("include-tags", false)
		expect(await submit()).toEqual({
			customer_code: "ACME",
			sort_by: "epss",
			include_epss: true,
			include_tags: false
		})
	})

	it("narrows it to agents with every tag picked, from the customer's own tags", async () => {
		const { wrapper, select, pick, submit } = await form()
		expect(assetOptions).toHaveBeenCalledWith(["ACME"])
		expect(select("tags").props("options")).toEqual([
			{ label: "pci", value: "pci" },
			{ label: "web-server", value: "web-server" },
			{ label: "web-server=IIS", value: "web-server=IIS" }
		])

		const hint = "Only agents with every one of these tags"
		await pick("tags", ["pci"])
		expect(wrapper.text()).not.toContain(hint)
		await pick("tags", ["pci", "web-server=IIS"])
		expect(wrapper.text()).toContain(hint)
		expect(await submit()).toEqual({
			customer_code: "ACME",
			tags: ["pci", "web-server=IIS"],
			sort_by: "epss",
			include_epss: true,
			include_tags: true
		})
	})

	it("lets go of a picked tag the next customer's agents don't have", async () => {
		const { pick, submit, select } = await form()
		await pick("tags", ["pci", "web-server=IIS"])

		await pick("customer", "GLOBEX")
		expect(assetOptions).toHaveBeenLastCalledWith(["GLOBEX"])
		expect(select("tags").props("value")).toEqual(["pci"]) // GLOBEX's PCI, whatever its case
		expect(await submit()).toEqual(expect.objectContaining({ customer_code: "GLOBEX", tags: ["pci"] }))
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
	expect((await filters({ tags: ["pci", "web-server=IIS"], sort_by: "epss" })).text()).toBe("Tagspci, web-server=IIS")
	expect((await filters({ sort_by: "detected_at", include_epss: false })).exists()).toBe(false)
})
