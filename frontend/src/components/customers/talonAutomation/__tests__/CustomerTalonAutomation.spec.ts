/**
 * The customer's AI Automation tab (talon-analyst D85, plan AP-2 frontend): every level's four
 * modes render and save as chosen, any mode directly (Q2); raising level 3 or 4 needs the
 * honest-risk acknowledgement and then sends `acknowledge_risk: true` (Q7); caps are only lowered.
 */
import type { TalonAutomationPolicy } from "@/api/endpoints/talonAutomation"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick } from "vue"
import CustomerTalonAutomation from "../CustomerTalonAutomation.vue"

const getPolicy = vi.fn()
const putPolicy = vi.fn()
// The Decisions card's list (AP-2b): empty here; `CustomerTalonAutomation-gate.spec.ts` covers it.
const listStarts = vi.fn()
// Level 2's approvals and their pin state (AP-6a, AP-6f): never answered, except where a test is about them.
const getCollectionSettings = vi.fn()

vi.mock("@/api", () => ({
	default: {
		talonAutomation: {
			getPolicy: (...a: unknown[]) => getPolicy(...a),
			putPolicy: (...a: unknown[]) => putPolicy(...a),
			listStarts: (...a: unknown[]) => listStarts(...a),
			// The verdict context card (D104 b): `TalonAutomationVerdicts.spec.ts` covers it.
			getVerdicts: () => new Promise(() => {}),
			getCollectionSettings: (...a: unknown[]) => getCollectionSettings(...a)
		}
	}
}))

const ModalStub = defineComponent({
	name: "Modal",
	props: { show: { type: Boolean, default: false } },
	setup:
		(props, { slots }) =>
		() =>
			props.show ? h("div", { "data-testid": "modal-stub" }, slots.default?.()) : null
})

const RISK_TEXT =
	"At levels 3 and 4 an automatic investigation runs commands on the alert's host without a person approving each one. Anyone who can write text into this customer's logs can try to steer such a command onto that host."

/** `TalonAutomationPolicyResponse` as CoPilot's AP-2 answers it (cap names from its `CAP_DEFAULTS`). */
function policy(over: Partial<TalonAutomationPolicy> = {}): TalonAutomationPolicy {
	return {
		success: true,
		message: "Talon automation policy retrieved",
		customer_code: "ACME",
		exists: true,
		automation_enabled: true,
		level_1_mode: "auto",
		level_2_mode: "off",
		level_3_mode: "off",
		level_4_mode: "off",
		level_2_artifacts: ["Windows.System.Pslist"],
		file_allow_globs: { windows: ["C:\\Users\\*\\Downloads\\*"] },
		caps: { commands_per_customer_day: 10 },
		effective_caps: { per_alert: 2, per_host_hour: 6, commands_per_customer_day: 10 },
		cap_defaults: { per_alert: 2, per_host_hour: 6, commands_per_customer_day: 20 },
		enforced_caps: ["per_alert", "per_host_hour"],
		startable_levels: [1],
		service_user_assigned: true,
		risk_acknowledgement_text: RISK_TEXT,
		risk_acknowledged_by_user_id: null,
		risk_acknowledged_by_username: null,
		risk_acknowledged_at: null,
		shadow_reviewed: null,
		version: 3,
		updated_by_user_id: 1,
		updated_by_username: "admin",
		updated_at: "2026-10-20T10:00:00Z",
		...over
	}
}

function render() {
	return mount(
		defineComponent({
			setup: () => () => h(NMessageProvider, null, () => h(CustomerTalonAutomation, { customerCode: "ACME" }))
		}),
		{ global: { stubs: { NModal: ModalStub, Modal: ModalStub } } }
	)
}

type Wrapper = ReturnType<typeof render>

async function choose(wrapper: Wrapper, level: number, mode: string) {
	await wrapper.get(`[data-testid="automation-level-${level}-${mode}"] input`).setValue(true)
	await nextTick()
}

function checked(wrapper: Wrapper, level: number) {
	return ["off", "shadow", "propose", "auto"].filter(
		mode =>
			(wrapper.get(`[data-testid="automation-level-${level}-${mode}"] input`).element as HTMLInputElement).checked
	)
}

function lastBody() {
	return putPolicy.mock.calls.at(-1)?.[1]
}

enableAutoUnmount(afterEach)

describe("customer AI Automation tab", () => {
	beforeEach(() => {
		setActivePinia(createPinia())
		getCollectionSettings.mockReset().mockReturnValue(new Promise(() => {}))
		getPolicy.mockReset().mockResolvedValue({ data: policy() })
		listStarts.mockReset().mockResolvedValue({
			data: {
				success: true,
				message: "",
				customer_code: "ACME",
				starts: [],
				can_judge: true,
				next_before_id: null
			}
		})
		putPolicy
			.mockReset()
			.mockImplementation((_code: string, body: Record<string, unknown>) =>
				Promise.resolve({ data: policy({ ...(body as Partial<TalonAutomationPolicy>), version: 4 }) })
			)
	})

	it("renders four modes for each of levels 1-4, with the stored mode chosen and shadow suggested", async () => {
		const wrapper = render()
		await flushPromises()
		expect(getPolicy).toHaveBeenCalledWith("ACME", expect.any(AbortSignal))
		for (const level of [1, 2, 3, 4]) {
			for (const mode of ["off", "shadow", "propose", "auto"]) {
				expect(wrapper.find(`[data-testid="automation-level-${level}-${mode}"]`).exists()).toBe(true)
			}
		}
		expect(checked(wrapper, 1)).toEqual(["auto"])
		expect(checked(wrapper, 3)).toEqual(["off"])
		expect(wrapper.get('[data-testid="automation-help"]').text()).toMatch(/suggest\s+shadow\s+first/)
		expect(wrapper.find('[data-testid="automation-decisions"]').exists()).toBe(true)
		// Propose is built (investigation cards, talon-analyst AP-5): no mode is tagged as unavailable.
		expect(wrapper.findAll('[data-testid$="-unavailable"]').map(tag => tag.attributes("data-testid"))).toEqual(
			[2, 3, 4].map(level => `automation-level-${level}-unavailable`)
		)
		// Only level 1 is startable today; 2-4 are marked, and still settable.
		expect(wrapper.find('[data-testid="automation-level-1-unavailable"]').exists()).toBe(false)
		for (const level of [2, 3, 4]) {
			expect(wrapper.find(`[data-testid="automation-level-${level}-unavailable"]`).text()).toBe(
				"Not available yet"
			)
		}
	})

	it("lists the caps by CoPilot's names, with defaults, overrides and what is enforced", async () => {
		const wrapper = render()
		await flushPromises()
		const rows = wrapper.findAll('[data-testid^="automation-cap-"][data-testid$="-override"]')
		expect(rows).toHaveLength(3)
		const commands = wrapper.get('[data-testid="automation-cap-commands_per_customer_day"]')
		expect(commands.text()).toContain("20")
		expect(commands.text()).toContain("10")
		expect(commands.text()).not.toContain("Enforced")
		expect(wrapper.get('[data-testid="automation-cap-per_alert"]').text()).toContain("Enforced")
	})

	it("saves any mode chosen directly at levels 1-2, without a risk confirm", async () => {
		const wrapper = render()
		await flushPromises()
		expect(wrapper.get('[data-testid="automation-save"]').attributes("disabled")).toBeDefined()
		await choose(wrapper, 1, "shadow")
		await choose(wrapper, 2, "auto") // straight from off to auto: no shadow gate
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-risk-dialog"]').exists()).toBe(false)
		expect(putPolicy).toHaveBeenCalledTimes(1)
		expect(putPolicy).toHaveBeenCalledWith("ACME", {
			level_1_mode: "shadow",
			level_2_mode: "auto",
			level_3_mode: "off",
			level_4_mode: "off",
			level_2_artifacts: ["Windows.System.Pslist"],
			file_allow_globs: { windows: ["C:\\Users\\*\\Downloads\\*"] },
			caps: { commands_per_customer_day: 10 },
			acknowledge_risk: false,
			expected_version: 3
		})
		expect(checked(wrapper, 2)).toEqual(["auto"])
		// A CoPilot before AP-6f answers no file mode: no files section, and no `file_mode` it would refuse.
		expect(wrapper.find('[data-testid="automation-files"]').exists()).toBe(false)
	})

	it("sends a lowered cap override, and null caps for a customer with none", async () => {
		getPolicy.mockResolvedValue({
			data: policy({ exists: false, version: 0, caps: null, level_2_artifacts: null, file_allow_globs: null })
		})
		const wrapper = render()
		await flushPromises()
		await choose(wrapper, 1, "shadow")
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(lastBody()).toMatchObject({
			caps: null,
			level_2_artifacts: null,
			file_allow_globs: null,
			expected_version: 0
		})

		const input = wrapper.get('[data-testid="automation-cap-per_alert-override"] input')
		await input.setValue("1")
		await input.trigger("blur")
		await nextTick()
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(lastBody().caps).toEqual({ per_alert: 1 })
	})

	it("edits level 2's artifacts: an approved one ticked is an edit, and the save sends the list sorted", async () => {
		const DNS = "Windows.System.DNSCache"
		const PREFETCH = "Windows.Forensics.Prefetch"
		const approved = { level_2_approved_artifacts: [PREFETCH, DNS] }
		getPolicy.mockResolvedValue({ data: policy({ level_2_artifacts: [DNS], ...approved }) })
		putPolicy.mockImplementation((_code: string, body: Record<string, unknown>) =>
			Promise.resolve({ data: policy({ ...(body as Partial<TalonAutomationPolicy>), ...approved, version: 4 }) })
		)
		const wrapper = render()
		await flushPromises()
		const save = () => wrapper.get('[data-testid="automation-save"]')
		const prefetch = () => wrapper.get(`[data-testid="automation-level-2-artifact-${PREFETCH}-check"]`)
		expect(save().attributes("disabled")).toBeDefined()

		await prefetch().trigger("click")
		expect(save().attributes("disabled")).toBeUndefined()
		await prefetch().trigger("click") // back to the list as read: nothing to save
		expect(save().attributes("disabled")).toBeDefined()

		await prefetch().trigger("click")
		await save().trigger("click")
		await flushPromises()
		expect(putPolicy).toHaveBeenCalledTimes(1)
		expect(lastBody()).toMatchObject({
			level_2_mode: "off",
			level_2_artifacts: [PREFETCH, DNS],
			expected_version: 3
		})
		// Saved: the list is CoPilot's answer, and there is nothing left to save.
		expect(prefetch().classes()).toContain("n-checkbox--checked")
		expect(save().attributes("disabled")).toBeDefined()
	})

	describe("level 2's single files (AP-6f)", () => {
		const DOWNLOADS = "C:\\Users\\*\\Downloads\\**"
		const TEMP = "C:\\Windows\\Temp\\*"
		/** Not in the order CoPilot sorts them in: an unchanged list goes back as read. */
		const STORED = { windows: [TEMP, DOWNLOADS] }
		const read = (over: Partial<TalonAutomationPolicy> = {}) =>
			policy({
				level_2_mode: "shadow",
				file_mode: "off",
				file_effective_mode: "off",
				file_allow_globs: STORED,
				file_invalid_globs: {},
				file_collection_approved: true,
				...over
			})

		const save = (wrapper: Wrapper) => wrapper.get('[data-testid="automation-save"]')
		const globs = (wrapper: Wrapper, os: string) =>
			wrapper.get<HTMLTextAreaElement>(`[data-testid="automation-files-${os}-globs"] textarea`)
		const fileMode = (wrapper: Wrapper, mode: string) =>
			wrapper.get<HTMLInputElement>(`[data-testid="automation-files-${mode}"] input`)

		beforeEach(() => {
			getPolicy.mockResolvedValue({ data: read() })
			putPolicy.mockImplementation((_code: string, body: Partial<TalonAutomationPolicy>) =>
				Promise.resolve({ data: read({ ...body, version: 4 }) })
			)
		})

		it("saves the file mode and the globs with the rest of the policy", async () => {
			const wrapper = render()
			await flushPromises()
			expect(save(wrapper).attributes("disabled")).toBeDefined()
			await fileMode(wrapper, "shadow").setValue(true)
			await globs(wrapper, "windows").setValue(`${TEMP}\nC:\\ProgramData\\*.exe\n`)
			await save(wrapper).trigger("click")
			await flushPromises()
			expect(lastBody()).toMatchObject({
				level_2_mode: "shadow",
				file_mode: "shadow",
				file_allow_globs: { windows: ["C:\\ProgramData\\*.exe", TEMP] },
				acknowledge_risk: false,
				expected_version: 3
			})
			// Saved: the boxes are CoPilot's answer, and there is nothing left to save.
			expect(globs(wrapper, "windows").element.value).toBe(`C:\\ProgramData\\*.exe\n${TEMP}`)
			expect(save(wrapper).attributes("disabled")).toBeDefined()

			await globs(wrapper, "windows").setValue("")
			await save(wrapper).trigger("click")
			await flushPromises()
			expect(lastBody()).toMatchObject({ file_mode: "shadow", file_allow_globs: null, expected_version: 4 })
		})

		it("sends files back as read when another setting changes", async () => {
			const wrapper = render()
			await flushPromises()
			await choose(wrapper, 1, "shadow")
			await save(wrapper).trigger("click")
			await flushPromises()
			expect(lastBody()).toMatchObject({ level_1_mode: "shadow", file_mode: "off", file_allow_globs: STORED })
		})

		it("can't save a glob CoPilot would refuse, and says where to look", async () => {
			const wrapper = render()
			await flushPromises()
			await choose(wrapper, 1, "shadow")
			expect(wrapper.find('[data-testid="automation-globs-invalid"]').exists()).toBe(false)
			await globs(wrapper, "windows").setValue("Downloads\\*")
			expect(save(wrapper).attributes("disabled")).toBeDefined()
			expect(wrapper.get('[data-testid="automation-globs-invalid"]').text()).toBe(
				"Fix level 2's file globs to save."
			)
			await wrapper.get('[data-testid="automation-reset"]').trigger("click")
			expect(globs(wrapper, "windows").element.value).toBe(`${TEMP}\n${DOWNLOADS}`)
			expect(wrapper.find('[data-testid="automation-globs-invalid"]').exists()).toBe(false)
		})

		describe("when another admin changed the policy first", () => {
			beforeEach(() => {
				putPolicy.mockRejectedValueOnce(
					Object.assign(new Error("refused"), {
						isAxiosError: true,
						response: {
							status: 409,
							data: {
								success: false,
								message:
									"The automation policy changed since it was read; read it again and review the change"
							}
						}
					})
				)
			})

			it("a save of something else doesn't put back the files they switched off", async () => {
				getPolicy.mockResolvedValue({ data: read({ file_mode: "auto" }) })
				const wrapper = render()
				await flushPromises()
				await choose(wrapper, 1, "shadow")
				getPolicy.mockResolvedValue({ data: read({ file_mode: "off", file_allow_globs: null, version: 5 }) })
				await save(wrapper).trigger("click")
				await flushPromises()
				expect(fileMode(wrapper, "off").element.checked).toBe(true)
				expect(globs(wrapper, "windows").element.value).toBe("")
				await save(wrapper).trigger("click")
				await flushPromises()
				expect(lastBody()).toMatchObject({
					level_1_mode: "shadow",
					file_mode: "off",
					file_allow_globs: null,
					expected_version: 5
				})
			})

			it("the files' edits are applied to what they saved, the saved mode beside the one chosen", async () => {
				const wrapper = render()
				await flushPromises()
				await fileMode(wrapper, "propose").setValue(true)
				await globs(wrapper, "windows").setValue(`${TEMP}\nC:\\ProgramData\\*.exe`)
				// They took TEMP off, which this admin left alone.
				getPolicy.mockResolvedValue({
					data: read({
						file_mode: "shadow",
						file_allow_globs: { windows: [DOWNLOADS, "D:\\*"] },
						version: 5
					})
				})
				await save(wrapper).trigger("click")
				await flushPromises()
				expect(wrapper.get('[data-testid="automation-reread"]').text()).toContain("version 5")
				expect(fileMode(wrapper, "propose").element.checked).toBe(true)
				expect(wrapper.get('[data-testid="automation-files-saved-mode"]').text()).toBe("Saved mode: Shadow")
				expect(globs(wrapper, "windows").element.value).toBe("C:\\ProgramData\\*.exe\nD:\\*")
				await save(wrapper).trigger("click")
				await flushPromises()
				expect(lastBody()).toMatchObject({
					file_mode: "propose",
					file_allow_globs: { windows: ["C:\\ProgramData\\*.exe", "D:\\*"] },
					expected_version: 5
				})
			})
		})

		it("reads the collection setting once for the artifacts and the files, and again on Reload", async () => {
			const DNS = "Windows.System.DNSCache"
			const setting = (matches: boolean) => ({
				data: {
					level_2_artifacts: [DNS],
					level_2_catalogue: { [DNS]: {} },
					level_2_definitions_match: { [DNS]: matches },
					file_collection_approved: true,
					file_definition_matches: matches
				}
			})
			getPolicy.mockResolvedValue({ data: read({ level_2_approved_artifacts: [DNS] }) })
			getCollectionSettings.mockResolvedValue(setting(false))
			const wrapper = render()
			await flushPromises()
			const changed = "Definition changed: won't run until approved again"
			const artifact = `[data-testid="automation-level-2-artifact-${DNS}-tag"]`
			expect(getCollectionSettings).toHaveBeenCalledTimes(1)
			expect(getCollectionSettings).toHaveBeenCalledWith(expect.any(AbortSignal))
			expect(wrapper.get(artifact).text()).toBe(changed)
			expect(wrapper.get('[data-testid="automation-files-approval"]').text()).toBe(changed)

			// Approved again through the API since.
			getCollectionSettings.mockResolvedValue(setting(true))
			await wrapper.get('[data-testid="automation-reload"]').trigger("click")
			await flushPromises()
			expect(getCollectionSettings).toHaveBeenCalledTimes(2)
			expect(wrapper.find(artifact).exists()).toBe(false)
			expect(wrapper.get('[data-testid="automation-files-approval"]').text()).toBe("Approved for this CoPilot")
		})

		it("marks the file caps as enforced, the bytes also as a size", async () => {
			const caps = { files_per_alert: 1, files_per_customer_day: 10, file_bytes_per_customer_day: 524288000 }
			getPolicy.mockResolvedValue({
				data: read({
					caps: { file_bytes_per_customer_day: 104857600 },
					cap_defaults: caps,
					effective_caps: { ...caps, file_bytes_per_customer_day: 104857600 },
					enforced_caps: Object.keys(caps)
				})
			})
			const wrapper = render()
			await flushPromises()
			const cap = (name: string) => wrapper.get(`[data-testid="automation-cap-${name}"]`).text()
			expect(cap("files_per_alert")).toMatch(/^Files per alert \(per 2 hours\).*Enforced$/s)
			expect(cap("files_per_customer_day")).toMatch(/^Files per customer \(any 24 hours\).*Enforced$/s)
			expect(cap("file_bytes_per_customer_day")).toMatch(/524288000\s*500MB.*104857600\s*100MB.*Enforced$/s)
			expect(cap("files_per_alert")).not.toMatch(/\dB/)
		})
	})

	for (const level of [3, 4]) {
		it(`raising level ${level} needs the acknowledgement, then sends acknowledge_risk: true`, async () => {
			const wrapper = render()
			await flushPromises()
			await choose(wrapper, level, "shadow")
			await wrapper.get('[data-testid="automation-save"]').trigger("click")
			await flushPromises()

			// Nothing is sent before the box is ticked; the honest risk is shown.
			expect(putPolicy).not.toHaveBeenCalled()
			const dialog = wrapper.get('[data-testid="automation-risk-dialog"]')
			expect(dialog.get('[data-testid="automation-risk-text"]').text()).toBe(RISK_TEXT) // CoPilot's own text
			const confirm = wrapper.get('[data-testid="automation-risk-confirm"]')
			expect(confirm.attributes("disabled")).toBeDefined()
			await confirm.trigger("click")
			await flushPromises()
			expect(putPolicy).not.toHaveBeenCalled()

			await wrapper.get('[data-testid="automation-risk-ack"]').trigger("click")
			await nextTick()
			expect(wrapper.get('[data-testid="automation-risk-confirm"]').attributes("disabled")).toBeUndefined()
			await wrapper.get('[data-testid="automation-risk-confirm"]').trigger("click")
			await flushPromises()
			expect(putPolicy).toHaveBeenCalledTimes(1)
			expect(lastBody()).toMatchObject({ [`level_${level}_mode`]: "shadow", acknowledge_risk: true })
			expect(wrapper.find('[data-testid="automation-risk-dialog"]').exists()).toBe(false)
		})
	}

	it("cancelling the risk confirm sends nothing and keeps the edit", async () => {
		const wrapper = render()
		await flushPromises()
		await choose(wrapper, 4, "auto")
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		await wrapper.get('[data-testid="automation-risk-cancel"]').trigger("click")
		await flushPromises()
		expect(putPolicy).not.toHaveBeenCalled()
		expect(wrapper.find('[data-testid="automation-risk-dialog"]').exists()).toBe(false)
		expect(checked(wrapper, 4)).toEqual(["auto"])
	})

	it("raising level 3 again (shadow to auto) asks again; lowering it does not", async () => {
		getPolicy.mockResolvedValue({ data: policy({ level_3_mode: "shadow" }) })
		const wrapper = render()
		await flushPromises()
		await choose(wrapper, 3, "auto")
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-risk-dialog"]').exists()).toBe(true)
		await wrapper.get('[data-testid="automation-risk-cancel"]').trigger("click")
		await flushPromises()

		await choose(wrapper, 3, "off")
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-risk-dialog"]').exists()).toBe(false)
		expect(lastBody()).toMatchObject({ level_3_mode: "off", acknowledge_risk: false })
	})

	for (const [status, text] of [
		[409, "The automation policy changed since it was read; read it again and review the change"],
		[409, "No level can be raised: the Talon service user isn't assigned to this customer"],
		[400, "Raising level 3 or 4 needs acknowledge_risk: true (the admin acknowledges the risk text)"]
	] as const) {
		it(`shows CoPilot's ${status} refusal and keeps the edit: ${text}`, async () => {
			putPolicy.mockRejectedValue(
				Object.assign(new Error("refused"), {
					isAxiosError: true,
					response: { status, data: { success: false, message: text } }
				})
			)
			const wrapper = render()
			await flushPromises()
			await choose(wrapper, 2, "shadow")
			await wrapper.get('[data-testid="automation-save"]').trigger("click")
			await flushPromises()
			expect(wrapper.get('[data-testid="automation-error"]').text()).toBe(text)
			expect(checked(wrapper, 2)).toEqual(["shadow"])
		})
	}

	it("warns when the switch is off or the service user isn't assigned", async () => {
		getPolicy.mockResolvedValue({ data: policy({ automation_enabled: false, service_user_assigned: false }) })
		const wrapper = render()
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-switch-off"]').exists()).toBe(true)
		expect(wrapper.find('[data-testid="automation-unassigned"]').exists()).toBe(true)
	})

	it("describes propose as a card at every level, and as the agreement gate's evidence at levels 2-4", async () => {
		const wrapper = render()
		await flushPromises()
		for (const level of [1, 2]) await choose(wrapper, level, "propose")
		const level1 = wrapper.get('[data-testid="automation-level-1-mode-text"]').text()
		const level2 = wrapper.get('[data-testid="automation-level-2-mode-text"]').text()
		for (const text of [level1, level2]) {
			expect(text).toMatch(/^Each action becomes a card on the alert and on the AI Analyst page's Approvals tab/)
			expect(text).toContain("nothing runs until a person approves it")
			expect(text).toContain("While Talon's propose switch is off, it records what would have run")
			expect(text).not.toMatch(/built|AP-5/)
		}
		expect(level1).not.toContain("agreement gate")
		expect(level2).toMatch(/people's decisions on it count toward this level's agreement gate\.$/)
	})

	it("moving level 3 from off to propose asks for the acknowledgement", async () => {
		const wrapper = render()
		await flushPromises()
		await choose(wrapper, 3, "propose")
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-risk-dialog"]').exists()).toBe(true)
		expect(putPolicy).not.toHaveBeenCalled()
	})

	it("after a tick, a cancel and a reopen, the box is unticked again", async () => {
		const wrapper = render()
		await flushPromises()
		await choose(wrapper, 4, "shadow")
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		await wrapper.get('[data-testid="automation-risk-ack"]').trigger("click")
		await nextTick()
		expect(wrapper.get('[data-testid="automation-risk-ack"]').classes()).toContain("n-checkbox--checked")
		expect(wrapper.get('[data-testid="automation-risk-confirm"]').attributes("disabled")).toBeUndefined()
		await wrapper.get('[data-testid="automation-risk-cancel"]').trigger("click")
		await flushPromises()

		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(wrapper.get('[data-testid="automation-risk-ack"]').classes()).not.toContain("n-checkbox--checked")
		expect(wrapper.get('[data-testid="automation-risk-confirm"]').attributes("disabled")).toBeDefined()
		await wrapper.get('[data-testid="automation-risk-confirm"]').trigger("click")
		await flushPromises()
		expect(putPolicy).not.toHaveBeenCalled()
	})

	it("can't confirm the risk when CoPilot sent no risk text", async () => {
		getPolicy.mockResolvedValue({ data: policy({ risk_acknowledgement_text: "  " }) })
		const wrapper = render()
		await flushPromises()
		await choose(wrapper, 3, "shadow")
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-risk-text-missing"]').exists()).toBe(true)
		await wrapper.get('[data-testid="automation-risk-ack"]').trigger("click")
		await nextTick()
		expect(wrapper.get('[data-testid="automation-risk-confirm"]').attributes("disabled")).toBeDefined()
		await wrapper.get('[data-testid="automation-risk-confirm"]').trigger("click")
		await flushPromises()
		expect(putPolicy).not.toHaveBeenCalled()
	})

	it("on a stale-version 409, reads the policy again and keeps the edit for review", async () => {
		putPolicy.mockRejectedValueOnce(
			Object.assign(new Error("refused"), {
				isAxiosError: true,
				response: {
					status: 409,
					data: {
						success: false,
						message: "The automation policy changed since it was read; read it again and review the change"
					}
				}
			})
		)
		const wrapper = render()
		await flushPromises()
		getPolicy.mockResolvedValue({ data: policy({ level_1_mode: "shadow", version: 5 }) })
		await choose(wrapper, 2, "shadow")
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()

		expect(getPolicy).toHaveBeenCalledTimes(2)
		expect(wrapper.get('[data-testid="automation-reread"]').text()).toContain("version 5")
		// The admin's edit is kept (level 1 as they left it, level 2 as they set it), against version 5.
		expect(checked(wrapper, 1)).toEqual(["auto"])
		expect(checked(wrapper, 2)).toEqual(["shadow"])
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(lastBody()).toMatchObject({ level_1_mode: "auto", level_2_mode: "shadow", expected_version: 5 })
	})

	it("an unassigned-customer 409 doesn't read the policy again", async () => {
		putPolicy.mockRejectedValue(
			Object.assign(new Error("refused"), {
				isAxiosError: true,
				response: {
					status: 409,
					data: {
						success: false,
						message: "No level can be raised: the Talon service user isn't assigned to this customer"
					}
				}
			})
		)
		const wrapper = render()
		await flushPromises()
		await choose(wrapper, 2, "shadow")
		await wrapper.get('[data-testid="automation-save"]').trigger("click")
		await flushPromises()
		expect(getPolicy).toHaveBeenCalledTimes(1)
		expect(wrapper.find('[data-testid="automation-reread"]').exists()).toBe(false)
	})

	it("reload reads the policy again and drops the edit", async () => {
		const wrapper = render()
		await flushPromises()
		await choose(wrapper, 2, "auto")
		await wrapper.get('[data-testid="automation-reload"]').trigger("click")
		await flushPromises()
		expect(getPolicy).toHaveBeenCalledTimes(2)
		expect(checked(wrapper, 2)).toEqual(["off"])
	})
})
