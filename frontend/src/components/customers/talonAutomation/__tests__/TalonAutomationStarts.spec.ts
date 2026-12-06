/**
 * The automated starts and dry runs to decide on (talon-analyst plan AP-2b frontend, SPEC D104;
 * `GET /api/talon/v2/automation/{customer_code}/starts`, `PUT …/starts/{id}/judgment`):
 * - a dry run takes "Would run" / "Would not run", an automated start "Appropriate" / "Should not
 *   have run"; a disagree needs a reason from CoPilot's closed list; a decision can be changed or
 *   cleared; the answer replaces the row and passes the level's gate up;
 * - only CoPilot's `can_judge` (an admin, or a responder assigned to the customer) gets controls, and
 *   only on a row CoPilot marks `judgeable`;
 * - the customer's list filters by level, kind and decision and pages by `before_id`; an alert's list
 *   asks for that alert only, without filters or a link back to it;
 * - what talon-analyst's request named (the host) is untrusted text;
 * - a single file's row (plan AP-6f, SPEC D107) shows its path with every character visible, and where
 *   the collection is, with the file's size and SHA-256.
 */
import type { TalonAutomationStart } from "@/api/endpoints/talonAutomation"
import { enableAutoUnmount, flushPromises, mount, RouterLinkStub } from "@vue/test-utils"
import { NMessageProvider, NSelect } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick } from "vue"
import TalonAutomationStarts from "../TalonAutomationStarts.vue"

const listStarts = vi.fn()
const judgeStart = vi.fn()
const messageSuccess = vi.fn()
const messageError = vi.fn()

vi.mock("@/api", () => ({
	default: {
		talonAutomation: {
			listStarts: (...a: unknown[]) => listStarts(...a),
			judgeStart: (...a: unknown[]) => judgeStart(...a)
		}
	}
}))

vi.mock("naive-ui", async importOriginal => {
	const actual = await importOriginal<typeof import("naive-ui")>()
	return { ...actual, useMessage: () => ({ success: messageSuccess, error: messageError }) }
})

function start(id: number, over: Partial<TalonAutomationStart> = {}): TalonAutomationStart {
	return {
		id,
		created_at: "2026-11-30T10:00:00",
		alert_id: 840,
		hostname: "WIN-ACME-01",
		velociraptor_id: "C.00000000000000a1",
		level: 2,
		mode: "shadow",
		artifact: "Windows.System.DNSCache",
		parameters: null,
		verdict: "would_start",
		code: null,
		job_id: "copilot-inv-840-1",
		trigger_source: "pipeline",
		model: "claude-sonnet-5-5",
		judgeable: true,
		judgment: null,
		judgment_reason: null,
		judged_by_username: null,
		judged_at: null,
		...over
	}
}

function page(starts: TalonAutomationStart[], over: Record<string, unknown> = {}) {
	return {
		data: {
			success: true,
			message: "",
			customer_code: "ACME",
			starts,
			can_judge: true,
			next_before_id: null,
			...over
		}
	}
}

const GATE = {
	level: 2,
	target_mode: "auto",
	effective_mode: "propose",
	state: "earned",
	floor: 0.8,
	agreed: 11,
	decided: 11,
	lower_bound: 0.8026,
	upper_bound: 1,
	earned: true,
	agreements_needed: 0,
	should_not_have_run_marks: 0,
	marks_to_demote: 2,
	override_by_username: null,
	override_at: null,
	demoted_at: null,
	demoted_code: null,
	demoted_reason: null
}

function render(props: Record<string, unknown> = {}) {
	return mount(
		defineComponent({
			setup: () => () =>
				h(NMessageProvider, null, () => h(TalonAutomationStarts, { customerCode: "ACME", ...props }))
		}),
		{ global: { stubs: { RouterLink: RouterLinkStub } } }
	)
}

type Wrapper = ReturnType<typeof render>

function selectWith(wrapper: Wrapper, testId: string) {
	const select = wrapper.findAllComponents(NSelect).find(s => s.attributes("data-testid") === testId)
	if (!select) throw new Error(`no select ${testId}`)
	return select
}

/** Each row's decision line (the filters' "automation-starts-…" ids don't match the prefix). */
const ROW_DECISIONS = '[data-testid^="automation-start-"][data-testid$="-decision"]'

/** An element's text with its runs of whitespace as one space, as a browser shows it. */
function textOf(wrapper: Wrapper, testId: string) {
	return wrapper.get(`[data-testid="${testId}"]`).text().replace(/\s+/g, " ").trim()
}

function lastQuery() {
	return listStarts.mock.calls.at(-1)?.[1]
}

enableAutoUnmount(afterEach)

describe("automated starts and dry runs to decide on", () => {
	beforeEach(() => {
		setActivePinia(createPinia())
		messageSuccess.mockReset()
		messageError.mockReset()
		judgeStart.mockReset()
		listStarts
			.mockReset()
			.mockResolvedValue(
				page([
					start(2, { mode: "auto", verdict: "started", level: 4, artifact: "Windows.System.Pslist" }),
					start(1)
				])
			)
	})

	it("lists the customer's rows newest first, with each kind's decisions and the alert linked", async () => {
		const wrapper = render()
		await flushPromises()
		expect(listStarts).toHaveBeenCalledWith(
			"ACME",
			{ level: null, mode: null, judged: null, limit: 25, before_id: null },
			expect.any(AbortSignal)
		)
		const rows = wrapper.findAll(ROW_DECISIONS)
		expect(rows).toHaveLength(2)
		expect(wrapper.get('[data-testid="automation-start-2-kind"]').text()).toBe("Automated start")
		expect(wrapper.get('[data-testid="automation-start-2-agree"]').text()).toBe("Appropriate")
		expect(wrapper.get('[data-testid="automation-start-2-disagree"]').text()).toBe("Should not have run…")
		expect(wrapper.get('[data-testid="automation-start-1-kind"]').text()).toBe("Dry run")
		expect(wrapper.get('[data-testid="automation-start-1-agree"]').text()).toBe("Would run")
		expect(wrapper.get('[data-testid="automation-start-1-disagree"]').text()).toBe("Would not run…")
		expect(wrapper.get('[data-testid="automation-start-1-verdict"]').text()).toBe("Would start")
		expect(wrapper.get('[data-testid="automation-start-1-level"]').text()).toBe("Level 2")
		const link = wrapper.get('[data-testid="automation-start-1-alert"]').findComponent(RouterLinkStub)
		expect(link.props("to")).toEqual({ name: "IncidentManagement-Alert", params: { id: "840" } })
		expect(wrapper.find('[data-testid="automation-starts-read-only"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="automation-starts-intro"]').exists()).toBe(false)
	})

	it("an agreement is sent without a reason, replaces the row and passes the gate up", async () => {
		judgeStart.mockResolvedValue({
			data: {
				success: true,
				message: "Judgment saved; level 2 has earned auto",
				start: start(1, { judgment: "agree", judged_by_username: "admin", judged_at: "2026-11-30T10:05:00" }),
				level_gate: GATE
			}
		})
		const outer = render()
		await flushPromises()
		await outer.get('[data-testid="automation-start-1-agree"]').trigger("click")
		await flushPromises()
		expect(judgeStart).toHaveBeenCalledWith(1, { judgment: "agree", reason: null })
		expect(outer.get('[data-testid="automation-start-1-judgment"]').text()).toBe("Would run")
		expect(outer.get('[data-testid="automation-start-1-decision"]').text()).toContain("by admin")
		expect(messageSuccess).toHaveBeenCalledWith("Judgment saved; level 2 has earned auto")
		expect(outer.findComponent(TalonAutomationStarts).emitted("gate")).toEqual([[GATE]])
	})

	it("a disagreement needs a reason from the list before it is sent", async () => {
		judgeStart.mockResolvedValue({
			data: {
				success: true,
				message: "Judgment saved; level 4 was demoted to propose",
				start: start(2, {
					mode: "auto",
					verdict: "started",
					level: 4,
					judgment: "disagree",
					judgment_reason: "UNSAFE"
				}),
				level_gate: null
			}
		})
		const wrapper = render()
		await flushPromises()
		await wrapper.get('[data-testid="automation-start-2-disagree"]').trigger("click")
		const save = wrapper.get('[data-testid="automation-start-2-save"]')
		expect(save.attributes("disabled")).toBeDefined()
		const reasons = selectWith(wrapper, "automation-start-2-reason-select")
		const offered = (reasons.props("options") as { children: { value: string }[] }[]).flatMap(group =>
			group.children.map(option => option.value)
		)
		expect(offered).toEqual([
			"NOT_NEEDED",
			"WRONG_TARGET",
			"TOO_INTRUSIVE",
			"UNSAFE",
			"OTHER",
			"DUPLICATE",
			"HOST_UNAVAILABLE",
			"ALREADY_COLLECTED"
		])
		reasons.vm.$emit("update:value", "UNSAFE")
		await nextTick()
		await wrapper.get('[data-testid="automation-start-2-save"]').trigger("click")
		await flushPromises()
		expect(judgeStart).toHaveBeenCalledWith(2, { judgment: "disagree", reason: "UNSAFE" })
		expect(wrapper.get('[data-testid="automation-start-2-judgment"]').text()).toBe("Should not have run")
		expect(wrapper.get('[data-testid="automation-start-2-reason"]').text()).toBe("Unsafe")
	})

	it("a decision is changed or cleared, and a neutral reason says it counts neither way", async () => {
		listStarts.mockResolvedValue(
			page([start(1, { judgment: "disagree", judgment_reason: "DUPLICATE", judged_by_username: "resp" })])
		)
		judgeStart.mockResolvedValue({
			data: { success: true, message: "Judgment saved", start: start(1), level_gate: null }
		})
		const wrapper = render()
		await flushPromises()
		expect(textOf(wrapper, "automation-start-1-reason")).toBe("Duplicate (counts neither way)")
		await wrapper.get('[data-testid="automation-start-1-change"]').trigger("click")
		// The editor opens on the decision as it is.
		expect(selectWith(wrapper, "automation-start-1-reason-select").props("value")).toBe("DUPLICATE")
		await wrapper.get('[data-testid="automation-start-1-cancel"]').trigger("click")
		await wrapper.get('[data-testid="automation-start-1-clear"]').trigger("click")
		await flushPromises()
		expect(judgeStart).toHaveBeenCalledWith(1, { judgment: null, reason: null })
		expect(wrapper.find('[data-testid="automation-start-1-judgment"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="automation-start-1-agree"]').exists()).toBe(true)
	})

	it("without can_judge there are no controls, only the decisions and a note", async () => {
		listStarts.mockResolvedValue(
			page([start(1, { judgment: "agree", judged_by_username: "resp" }), start(3)], { can_judge: false })
		)
		const wrapper = render()
		await flushPromises()
		expect(wrapper.get('[data-testid="automation-starts-read-only"]').text()).toContain(
			"Only an admin, or a responder assigned to this customer"
		)
		expect(wrapper.find('[data-testid="automation-start-1-change"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="automation-start-3-agree"]').exists()).toBe(false)
		expect(wrapper.get('[data-testid="automation-start-3-undecided"]').text()).toBe("Not decided")
		expect(wrapper.get('[data-testid="automation-start-1-judgment"]').text()).toBe("Would run")
	})

	it("a row CoPilot won't take a decision on says why, with no controls", async () => {
		listStarts.mockResolvedValue(
			page([
				start(5, { mode: "auto", verdict: "failed", judgeable: false }),
				start(6, {
					level: null,
					artifact: "Custom.Thing",
					judgeable: false,
					verdict: "refused",
					code: "SERVICE_REFUSED"
				})
			])
		)
		const wrapper = render()
		await flushPromises()
		expect(wrapper.get('[data-testid="automation-start-5-undecided"]').text()).toBe(
			"It didn't start: nothing to decide"
		)
		expect(wrapper.get('[data-testid="automation-start-6-undecided"]').text()).toBe(
			"Not in CoPilot's catalogue: nothing to decide"
		)
		expect(wrapper.get('[data-testid="automation-start-6-verdict"]').text()).toBe("Refused (SERVICE_REFUSED)")
		expect(wrapper.find('[data-testid="automation-start-5-agree"]').exists()).toBe(false)
	})

	it("filters by level, kind and decision, and pages by before_id", async () => {
		listStarts.mockResolvedValueOnce(page([start(9), start(8)], { next_before_id: 8 }))
		const wrapper = render()
		await flushPromises()
		listStarts.mockResolvedValueOnce(page([start(7)], { next_before_id: null }))
		await wrapper.get('[data-testid="automation-starts-more"]').trigger("click")
		await flushPromises()
		expect(lastQuery()).toEqual({ level: null, mode: null, judged: null, limit: 25, before_id: 8 })
		expect(wrapper.findAll(ROW_DECISIONS)).toHaveLength(3)
		expect(wrapper.find('[data-testid="automation-starts-more"]').exists()).toBe(false)

		listStarts.mockResolvedValue(page([]))
		selectWith(wrapper, "automation-starts-filter-level").vm.$emit("update:value", 3)
		await flushPromises()
		selectWith(wrapper, "automation-starts-filter-kind").vm.$emit("update:value", "auto")
		await flushPromises()
		selectWith(wrapper, "automation-starts-filter-decision").vm.$emit("update:value", "no")
		await flushPromises()
		expect(lastQuery()).toEqual({ level: 3, mode: "auto", judged: false, limit: 25, before_id: null })
		expect(wrapper.get('[data-testid="automation-starts-empty"]').text()).toBe("Nothing matches these filters.")
	})

	it("an alert's list asks for that alert only, without filters or a link back to it", async () => {
		listStarts.mockResolvedValue(page([start(1)]))
		const wrapper = render({ alertId: 840 })
		await flushPromises()
		expect(listStarts).toHaveBeenCalledWith(
			"ACME",
			{ alert_id: 840, limit: 25, before_id: null },
			expect.any(AbortSignal)
		)
		expect(wrapper.find('[data-testid="automation-starts-filter-level"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="automation-start-1-alert"]').exists()).toBe(false)
		// The alert's panel says what deciding is for; the customer's section says it itself.
		expect(wrapper.get('[data-testid="automation-starts-intro"]').text()).toContain("earns automation levels 2–4")
		listStarts.mockResolvedValue(page([]))
		const empty = render({ alertId: 841 })
		await flushPromises()
		expect(empty.get('[data-testid="automation-starts-empty"]').text()).toBe(
			"No automated actions or dry runs for this alert."
		)
	})

	it("what talon-analyst's request named is untrusted text", async () => {
		listStarts.mockResolvedValue(page([start(1, { hostname: "WIN\u202Eexe.01", parameters: [["Path", "C:\\x"]] })]))
		const wrapper = render()
		await flushPromises()
		const host = wrapper.get('[data-testid="automation-start-1-host"]')
		expect(host.find("bdi").exists()).toBe(true)
		expect(host.get('[data-testid="talon-untrusted-escape"]').text()).toBe("⟨U+202E⟩")
		expect(wrapper.get('[data-testid="automation-start-1-parameters"]').text()).toContain("C:\\x")
	})

	it("a file's row shows its path with every character visible, and no state on a dry run", async () => {
		const FILE = { artifact: "Generic.Collectors.File", file_bytes: null, file_sha256: null, file_state: null }
		listStarts.mockResolvedValue(
			page([
				// Long runs of spaces, a no-break space, a Cyrillic letter: all valid in a path.
				start(3, { ...FILE, file_path: `C:\\Users\\ann\\invoice.pdf${" ".repeat(40)}.exe` }),
				start(2, { ...FILE, file_path: "C:\\Temp\\a\u00A0b\\p\u0430y.exe" }),
				// Refused by the path rules: CoPilot stores it escaped.
				start(1, {
					...FILE,
					file_path: "C:\\Temp\\x<U+202E>txt.exe",
					verdict: "refused",
					code: "FILE_PATH_REFUSED"
				})
			])
		)
		const wrapper = render()
		await flushPromises()
		const path = (id: number) => wrapper.get(`[data-testid="automation-start-${id}-file-path"]`)
		expect(path(3).text()).toBe("C:\\Users\\ann\\invoice.pdf⟨␠×40⟩.exe")
		expect(path(2).get('[data-testid="talon-untrusted-escape"]').text()).toBe("⟨U+00A0⟩")
		expect(path(2).get('[data-testid="talon-command-nonascii"]').text()).toBe("\u0430")
		expect(path(1).text()).toBe("C:\\Temp\\x<U+202E>txt.exe")
		// A box of rows cut to fit it, never one that scrolls sideways (`inline`).
		expect(path(1).element.tagName).toBe("PRE")
		expect(textOf(wrapper, "automation-start-1-verdict")).toBe("Refused (FILE_PATH_REFUSED)")
		expect(wrapper.find('[data-testid="automation-start-3-file-state"]').exists()).toBe(false)
		expect(wrapper.get('[data-testid="automation-start-3-agree"]').text()).toBe("Would run")
	})

	it("a started file collection says where it is, with the file's size and SHA-256 once kept", async () => {
		const SHA256 = "0f".repeat(32)
		const started = (id: number, over: Partial<TalonAutomationStart>) =>
			start(id, {
				mode: "auto",
				verdict: "started",
				artifact: "Generic.Collectors.File",
				file_path: "C:\\Temp\\a.exe",
				file_bytes: null,
				file_sha256: null,
				...over
			})
		listStarts.mockResolvedValue(
			page([
				started(5, { file_state: "pending" }),
				started(4, { file_state: "collected", file_bytes: 184832, file_sha256: SHA256 }),
				started(3, { file_state: "collected", file_bytes: 0, file_sha256: SHA256 }),
				started(2, { file_state: "mismatch", code: "FILE_PATH_MISMATCH" }),
				start(1)
			])
		)
		const wrapper = render()
		await flushPromises()
		const state = (id: number) =>
			wrapper
				.findAll(`[data-testid="automation-start-${id}-file-state"] > span`)
				.map(part => part.text().replace(/\s+/g, " "))
		expect(state(5)).toEqual(["Being collected"])
		expect(state(4)).toEqual(["Collected into the host's data store", "180.5KB", `SHA-256 ${SHA256}`])
		expect(state(3)[1]).toBe("0B") // an empty file is a file
		expect(state(2)).toEqual([
			"Discarded: what Velociraptor collected wasn't exactly this file (FILE_PATH_MISMATCH)"
		])
		expect(wrapper.find('[data-testid="automation-start-1-file"]').exists()).toBe(false) // an artifact's row
	})

	it("a refused decision says CoPilot's reason and leaves the row as it was", async () => {
		judgeStart.mockRejectedValue(
			Object.assign(new Error("409"), {
				isAxiosError: true,
				response: {
					status: 409,
					data: { detail: "Only a dry run, or an automated start that started or may have, can be judged" }
				}
			})
		)
		const wrapper = render()
		await flushPromises()
		await wrapper.get('[data-testid="automation-start-1-agree"]').trigger("click")
		await flushPromises()
		expect(messageError).toHaveBeenCalledWith(
			"Only a dry run, or an automated start that started or may have, can be judged"
		)
		expect(wrapper.find('[data-testid="automation-start-1-judgment"]').exists()).toBe(false)
	})

	it("a list CoPilot refuses shows its reason", async () => {
		listStarts.mockRejectedValue(
			Object.assign(new Error("403"), {
				isAxiosError: true,
				response: {
					status: 403,
					data: { detail: "Only an admin, an analyst or a responder may read the automated actions" }
				}
			})
		)
		const wrapper = render()
		await flushPromises()
		expect(wrapper.get('[data-testid="automation-starts-error"]').text()).toBe(
			"Only an admin, an analyst or a responder may read the automated actions"
		)
		expect(wrapper.find('[data-testid="automation-starts-empty"]').exists()).toBe(false)
	})
})
