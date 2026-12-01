/**
 * The verdict context beside the agreement gate's score (talon-analyst plan AP-2b, SPEC D104 b; CoPilot's
 * `GET /api/talon/v2/automation/{customer_code}/verdicts`): the agreement CoPilot computed, the counts by
 * verdict and severity with the agreeing ones bold and Medium's muted (it counts neither way), what
 * wasn't counted (testing and Medium included, with why),
 * an unreadable verdict column, `capped`, and CoPilot's refusal as its fixed text. Context only.
 */
import type { TalonAutomationVerdicts as Verdicts } from "@/api/endpoints/talonAutomation"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import TalonAutomationVerdicts from "../TalonAutomationVerdicts.vue"

const getVerdicts = vi.fn()

vi.mock("@/api", () => ({
	default: { talonAutomation: { getVerdicts: (...a: unknown[]) => getVerdicts(...a) } }
}))

function counts(values: Partial<Verdicts["true_positive"]> = {}): Verdicts["true_positive"] {
	return { Critical: 0, High: 0, Medium: 0, Low: 0, Informational: 0, ...values }
}

function verdicts(over: Partial<Verdicts> = {}): Verdicts {
	return {
		success: true,
		message: "Talon verdict context retrieved",
		customer_code: "ACME",
		days: 90,
		since: "2026-09-02T12:00:00+00:00",
		reports: 30,
		testing_left_out: 3,
		undecided: 4,
		unrated: 0,
		true_positive: counts({ Critical: 2, High: 8, Medium: 3, Low: 2 }),
		false_positive: counts({ High: 1, Medium: 2, Low: 3, Informational: 3 }),
		verdicts: "read",
		capped: false,
		agreed: 16,
		compared: 19,
		neutral: 5,
		...over
	}
}

function render() {
	return mount(TalonAutomationVerdicts, { props: { customerCode: "ACME" } })
}

function textOf(wrapper: ReturnType<typeof render>, testId: string) {
	return wrapper.get(`[data-testid="${testId}"]`).text().replace(/\s+/g, " ").trim()
}

enableAutoUnmount(afterEach)

describe("the verdict context", () => {
	beforeEach(() => {
		setActivePinia(createPinia())
		getVerdicts.mockReset().mockResolvedValue({ data: verdicts() })
	})

	it("shows CoPilot's agreement, the counts with the agreeing ones marked, and what wasn't counted", async () => {
		const wrapper = render()
		await flushPromises()
		expect(getVerdicts).toHaveBeenCalledWith("ACME", expect.any(AbortSignal))
		expect(textOf(wrapper, "automation-verdicts-agreement")).toBe(
			"16 of 19 decided alerts agreed with Talon's severity (84%)"
		)
		const cells = (row: string) =>
			wrapper
				.get(`[data-testid="automation-verdicts-${row}"]`)
				.findAll("td")
				.map(td => td.text())
		expect(cells("true_positive")).toEqual(["True positive", "2", "8", "3", "2", "0"])
		expect(cells("false_positive")).toEqual(["False positive", "0", "1", "2", "3", "3"])
		// Agreeing cells are bold (a true positive rated High or above, a false positive Low or below);
		// Medium's are muted, as either verdict: they count neither way.
		const marked = (row: string, cls: string) =>
			wrapper
				.get(`[data-testid="automation-verdicts-${row}"]`)
				.findAll("td")
				.map(td => td.classes().includes(cls))
		expect(marked("true_positive", "font-semibold")).toEqual([false, true, true, false, false, false])
		expect(marked("false_positive", "font-semibold")).toEqual([false, false, false, false, true, true])
		expect(marked("true_positive", "text-secondary")).toEqual([false, false, false, true, false, false])
		expect(marked("false_positive", "text-secondary")).toEqual([false, false, false, true, false, false])
		expect(textOf(wrapper, "automation-verdicts-left-out")).toMatch(
			/^Not counted: 3 reports that suspected testing, 4 alerts without a verdict yet, 5 decided alerts rated Medium\. A report that suspected testing still rates/
		)
		expect(wrapper.find('[data-testid="automation-verdicts-unreadable"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="automation-verdicts-capped"]').exists()).toBe(false)
	})

	it("says when nothing is decided yet", async () => {
		getVerdicts.mockResolvedValue({
			data: verdicts({ agreed: 0, compared: 0, neutral: 0, true_positive: counts(), false_positive: counts() })
		})
		const wrapper = render()
		await flushPromises()
		expect(textOf(wrapper, "automation-verdicts-agreement")).toBe(
			"No alert with a report has a true or false positive verdict yet."
		)
		expect(textOf(wrapper, "automation-verdicts-left-out")).toMatch(
			/^Not counted: 3 reports that suspected testing, 4 alerts without a verdict yet\. /
		)
	})

	it("says when the decided alerts were all rated Medium or unrated, and names them", async () => {
		getVerdicts.mockResolvedValue({
			data: verdicts({
				agreed: 0,
				compared: 0,
				neutral: 1,
				unrated: 1,
				true_positive: counts({ Medium: 1 }),
				false_positive: counts()
			})
		})
		const wrapper = render()
		await flushPromises()
		expect(textOf(wrapper, "automation-verdicts-agreement")).toBe("No decided alert counts either way yet.")
		expect(textOf(wrapper, "automation-verdicts-left-out")).toMatch(
			/^Not counted: 3 reports that suspected testing, 4 alerts without a verdict yet, 1 decided alert rated Medium, 1 report without a severity\. /
		)
	})

	it.each([
		["missing", "missing"],
		["denied", "not granted to its read-only user"]
	] as const)("says when Talon can't read the verdicts (%s)", async (readable, words) => {
		getVerdicts.mockResolvedValue({ data: verdicts({ verdicts: readable }) })
		const wrapper = render()
		await flushPromises()
		expect(textOf(wrapper, "automation-verdicts-unreadable")).toContain(words)
	})

	it("says when only the newest investigations were counted", async () => {
		getVerdicts.mockResolvedValue({ data: verdicts({ capped: true }) })
		const wrapper = render()
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-verdicts-capped"]').exists()).toBe(true)
	})

	it("shows CoPilot's refusal as its fixed text", async () => {
		const detail =
			"This Talon can't count verdicts yet: upgrade talon-analyst, and check that its v2 API (TALON_V2_API) is on"
		getVerdicts.mockRejectedValue(
			Object.assign(new Error("404"), {
				isAxiosError: true,
				response: { status: 404, data: { detail, code: "unsupported" } }
			})
		)
		const wrapper = render()
		await flushPromises()
		expect(textOf(wrapper, "automation-verdicts-error")).toBe(detail)
		expect(wrapper.find('[data-testid="automation-verdicts-agreement"]').exists()).toBe(false)
	})
})
