/**
 * The agreement gate on the customer's AI Automation tab (talon-analyst plan AP-2b frontend, SPEC
 * D104; CoPilot's `level_gates` and `POST /api/talon/v2/automation/{customer_code}/promote`):
 * - each level 2–4 shows its state, what CoPilot enforces, "k of n agreed, lower bound x, floor y",
 *   what earning still needs, the marks, the model, the last demotion or the override;
 * - "Turn on auto" when earned sends a promotion on evidence after a confirm; "Turn on auto without
 *   evidence…" needs CoPilot's acknowledgement ticked and sends `acknowledge_no_evidence: true`;
 *   neither is offered for a level not aiming at auto, or already on it; both wait for unsaved
 *   edits and for the Talon service user; a stale version reads the policy again;
 * - auto at levels 2–4 says it is earned; a decision that changes a gate reads the policy again.
 */
import type { TalonAutomationLevelGate, TalonAutomationPolicy } from "@/api/endpoints/talonAutomation"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { NMessageProvider } from "naive-ui"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick } from "vue"
import CustomerTalonAutomation from "../CustomerTalonAutomation.vue"
import TalonAutomationStarts from "../TalonAutomationStarts.vue"

const getPolicy = vi.fn()
const putPolicy = vi.fn()
const promote = vi.fn()
const listStarts = vi.fn()

vi.mock("@/api", () => ({
	default: {
		talonAutomation: {
			getPolicy: (...a: unknown[]) => getPolicy(...a),
			putPolicy: (...a: unknown[]) => putPolicy(...a),
			promote: (...a: unknown[]) => promote(...a),
			listStarts: (...a: unknown[]) => listStarts(...a),
			// The verdict context card (D104 b): `TalonAutomationVerdicts.spec.ts` covers it.
			getVerdicts: () => new Promise(() => {}),
			// Level 2's approval and pin state (AP-6a): `TalonAutomationLevel2Artifacts.spec.ts` covers it.
			getCollectionSettings: () => new Promise(() => {})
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

const NO_EVIDENCE_TEXT =
	"This level hasn't earned auto: too few of this customer's people's decisions on its actions agree with Talon yet."

function gate(level: number, over: Partial<TalonAutomationLevelGate> = {}): TalonAutomationLevelGate {
	return {
		level,
		target_mode: "off",
		effective_mode: "off",
		state: "not_auto",
		floor: { 2: 0.8, 3: 0.85, 4: 0.9 }[level] ?? 0.8,
		agreed: 0,
		decided: 0,
		lower_bound: 0,
		upper_bound: 1,
		earned: false,
		agreements_needed: { 2: 11, 3: 16, 4: 25 }[level] ?? 11,
		should_not_have_run_marks: 0,
		marks_to_demote: level === 4 ? 1 : 2,
		override_by_username: null,
		override_at: null,
		demoted_at: null,
		demoted_code: null,
		demoted_reason: null,
		...over
	}
}

const EARNED_2 = gate(2, {
	target_mode: "auto",
	effective_mode: "propose",
	state: "earned",
	agreed: 11,
	decided: 11,
	lower_bound: 0.8026,
	earned: true,
	agreements_needed: 0
})
const UNEARNED_3 = gate(3, {
	target_mode: "auto",
	effective_mode: "propose",
	state: "unearned",
	agreed: 3,
	decided: 4,
	lower_bound: 0.3449,
	upper_bound: 0.9628,
	agreements_needed: 25
})
const DEMOTED_4 = gate(4, {
	target_mode: "auto",
	effective_mode: "propose",
	state: "demoted",
	agreed: 0,
	decided: 1,
	lower_bound: 0,
	upper_bound: 0.7302,
	should_not_have_run_marks: 1,
	agreements_needed: null,
	demoted_at: "2026-11-30T09:00:00",
	demoted_code: "SHOULD_NOT_HAVE_RUN",
	demoted_reason: "1 'should not have run' mark in the last 30 days"
})

function policy(over: Partial<TalonAutomationPolicy> = {}): TalonAutomationPolicy {
	return {
		success: true,
		message: "Talon automation policy retrieved",
		customer_code: "ACME",
		exists: true,
		automation_enabled: true,
		level_1_mode: "auto",
		level_2_mode: "auto",
		level_3_mode: "auto",
		level_4_mode: "auto",
		level_gates: [EARNED_2, UNEARNED_3, DEMOTED_4],
		automation_model: "claude-sonnet-5-5",
		automation_model_since: "2026-11-29T12:00:00",
		no_evidence_acknowledgement_text: NO_EVIDENCE_TEXT,
		level_2_artifacts: null,
		file_allow_globs: null,
		caps: null,
		effective_caps: { per_alert: 2 },
		cap_defaults: { per_alert: 2 },
		enforced_caps: ["per_alert"],
		startable_levels: [1],
		service_user_assigned: true,
		risk_acknowledgement_text: "The honest risk.",
		risk_acknowledged_by_user_id: 1,
		risk_acknowledged_by_username: "admin",
		risk_acknowledged_at: "2026-11-29T12:00:00",
		shadow_reviewed: null,
		version: 3,
		updated_by_user_id: 1,
		updated_by_username: "admin",
		updated_at: "2026-11-29T12:00:00",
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

function textOf(wrapper: Wrapper, testId: string) {
	return wrapper.get(`[data-testid="${testId}"]`).text().replace(/\s+/g, " ").trim()
}

enableAutoUnmount(afterEach)

describe("the agreement gate on the AI Automation tab", () => {
	beforeEach(() => {
		setActivePinia(createPinia())
		getPolicy.mockReset().mockResolvedValue({ data: policy() })
		putPolicy.mockReset()
		promote.mockReset()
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
	})

	it("shows each level 2-4's state, the numbers, what earning needs and the marks; level 1 has none", async () => {
		const wrapper = render()
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-gate-1"]').exists()).toBe(false)

		expect(textOf(wrapper, "automation-gate-2-state")).toBe("Earned")
		expect(textOf(wrapper, "automation-gate-2-effective")).toBe("Runs as propose")
		expect(textOf(wrapper, "automation-gate-2-evidence")).toBe(
			"11 of 11 decisions agreed with Talon · lower bound 0.80 · floor 0.80"
		)
		expect(wrapper.find('[data-testid="automation-gate-2-needed"]').exists()).toBe(false)
		expect(textOf(wrapper, "automation-gate-2-marks")).toBe(
			"0 of 2 “should not have run” marks in the last 30 days"
		)
		expect(textOf(wrapper, "automation-gate-2-window")).toBe(
			"Decisions on this level's actions in the last 90 days count, on the investigation model claude-sonnet-5-5."
		)

		expect(textOf(wrapper, "automation-gate-3-state")).toBe("Not earned yet")
		expect(textOf(wrapper, "automation-gate-3-evidence")).toBe(
			"3 of 4 decisions agreed with Talon · lower bound 0.34 · floor 0.85"
		)
		expect(textOf(wrapper, "automation-gate-3-needed")).toBe(
			"25 more agreeing decisions, with none against, would earn it."
		)

		expect(textOf(wrapper, "automation-gate-4-state")).toBe("Demoted to propose")
		expect(textOf(wrapper, "automation-gate-4-demotion")).toMatch(
			/^Demoted on .+: 1 'should not have run' mark in the last 30 days$/
		)
		expect(textOf(wrapper, "automation-gate-4-needed")).toBe(
			"More than 1,000 further agreeing decisions would be needed to earn it."
		)
		expect(textOf(wrapper, "automation-gate-4-marks")).toBe("1 of 1 “should not have run” mark in the last 30 days")
		// Auto at levels 2-4 is earned; level 1's auto runs.
		expect(textOf(wrapper, "automation-level-2-mode-text")).toMatch(/^Auto is earned at this level/)
		expect(textOf(wrapper, "automation-level-1-mode-text")).toMatch(/^Runs on the alert's own host/)
	})

	it("turns auto on for an earned level after a confirm, on evidence", async () => {
		promote.mockResolvedValue({
			data: policy({
				version: 4,
				level_gates: [{ ...EARNED_2, state: "auto", effective_mode: "auto" }, UNEARNED_3, DEMOTED_4]
			})
		})
		const wrapper = render()
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-gate-2-override"]').exists()).toBe(false)
		await wrapper.get('[data-testid="automation-gate-2-promote"]').trigger("click")
		await nextTick()
		expect(textOf(wrapper, "automation-promote-evidence")).toBe(
			"11 of 11 decisions agreed with Talon: the lower bound 0.80 meets level 2's floor of 0.80."
		)
		expect(wrapper.find('[data-testid="automation-promote-ack"]').exists()).toBe(false)
		await wrapper.get('[data-testid="automation-promote-confirm"]').trigger("click")
		await flushPromises()
		expect(promote).toHaveBeenCalledWith("ACME", { level: 2, acknowledge_no_evidence: false, expected_version: 3 })
		expect(textOf(wrapper, "automation-gate-2-state")).toBe("On auto (earned)")
		expect(wrapper.find('[data-testid="automation-gate-2-promote"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="automation-promote-dialog"]').exists()).toBe(false)
	})

	it("without evidence, the acknowledgement must be ticked, and it is sent", async () => {
		promote.mockResolvedValue({
			data: policy({
				version: 4,
				level_gates: [
					EARNED_2,
					{
						...UNEARNED_3,
						state: "override",
						effective_mode: "auto",
						override_by_username: "admin",
						override_at: "2026-11-30T11:00:00"
					},
					DEMOTED_4
				]
			})
		})
		const wrapper = render()
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-gate-3-promote"]').exists()).toBe(false)
		await wrapper.get('[data-testid="automation-gate-3-override"]').trigger("click")
		await nextTick()
		expect(textOf(wrapper, "automation-promote-text")).toBe(NO_EVIDENCE_TEXT)
		const confirm = wrapper.get('[data-testid="automation-promote-confirm"]')
		expect(confirm.attributes("disabled")).toBeDefined()
		await confirm.trigger("click")
		expect(promote).not.toHaveBeenCalled()
		await wrapper.get('[data-testid="automation-promote-ack"]').trigger("click")
		await wrapper.get('[data-testid="automation-promote-confirm"]').trigger("click")
		await flushPromises()
		expect(promote).toHaveBeenCalledWith("ACME", { level: 3, acknowledge_no_evidence: true, expected_version: 3 })
		expect(textOf(wrapper, "automation-gate-3-state")).toBe("On auto without evidence")
		expect(textOf(wrapper, "automation-gate-3-overridden")).toMatch(/^Turned on without evidence by admin on /)
	})

	it("a demoted level that isn't earned is turned on only without evidence", async () => {
		const wrapper = render()
		await flushPromises()
		expect(wrapper.find('[data-testid="automation-gate-4-promote"]').exists()).toBe(false)
		expect(wrapper.find('[data-testid="automation-gate-4-override"]').exists()).toBe(true)
	})

	it("offers nothing for a level not aiming at auto, or already on it", async () => {
		getPolicy.mockResolvedValue({
			data: policy({
				level_2_mode: "shadow",
				level_gates: [
					gate(2, { target_mode: "shadow", effective_mode: "shadow", agreed: 11, decided: 11, earned: true }),
					{ ...UNEARNED_3, state: "auto", effective_mode: "auto", earned: true },
					{ ...DEMOTED_4, state: "override", effective_mode: "auto", demoted_at: null }
				]
			})
		})
		const wrapper = render()
		await flushPromises()
		expect(textOf(wrapper, "automation-gate-2-state")).toBe("Auto not chosen")
		for (const level of [2, 3, 4]) {
			expect(wrapper.find(`[data-testid="automation-gate-${level}-promote"]`).exists()).toBe(false)
			expect(wrapper.find(`[data-testid="automation-gate-${level}-override"]`).exists()).toBe(false)
		}
	})

	it("waits for unsaved edits, and for the Talon service user", async () => {
		const wrapper = render()
		await flushPromises()
		await wrapper.get('[data-testid="automation-level-1-shadow"] input').setValue(true)
		await nextTick()
		expect(wrapper.get('[data-testid="automation-gate-2-promote"]').attributes("disabled")).toBeDefined()
		expect(textOf(wrapper, "automation-gate-2-blocked")).toBe("Save or reset your changes first.")
		await wrapper.get('[data-testid="automation-gate-2-promote"]').trigger("click")
		expect(wrapper.find('[data-testid="automation-promote-dialog"]').exists()).toBe(false)

		getPolicy.mockResolvedValue({ data: policy({ service_user_assigned: false }) })
		const unassigned = render()
		await flushPromises()
		expect(textOf(unassigned, "automation-gate-2-blocked")).toBe(
			"Assign the Talon service user to this customer first."
		)
	})

	it("a promotion refused for a stale version reads the policy again and says why", async () => {
		const detail = "The automation policy changed since it was read; read it again and review the change"
		promote.mockRejectedValue(
			Object.assign(new Error("409"), { isAxiosError: true, response: { status: 409, data: { detail } } })
		)
		const wrapper = render()
		await flushPromises()
		expect(getPolicy).toHaveBeenCalledTimes(1)
		getPolicy.mockResolvedValue({ data: policy({ version: 5 }) })
		await wrapper.get('[data-testid="automation-gate-2-promote"]').trigger("click")
		await nextTick()
		await wrapper.get('[data-testid="automation-promote-confirm"]').trigger("click")
		await flushPromises()
		expect(getPolicy).toHaveBeenCalledTimes(2)
		expect(textOf(wrapper, "automation-error")).toBe(detail)
		expect(wrapper.find('[data-testid="automation-promote-dialog"]').exists()).toBe(false)
	})

	it("a decision that changes a level's gate reads the policy again", async () => {
		const wrapper = render()
		await flushPromises()
		expect(getPolicy).toHaveBeenCalledTimes(1)
		// The same gate again: nothing to read.
		wrapper.findComponent(TalonAutomationStarts).vm.$emit("gate", EARNED_2)
		await flushPromises()
		expect(getPolicy).toHaveBeenCalledTimes(1)
		wrapper.findComponent(TalonAutomationStarts).vm.$emit("gate", {
			...EARNED_2,
			state: "unearned",
			earned: false,
			agreed: 11,
			decided: 12
		})
		await flushPromises()
		expect(getPolicy).toHaveBeenCalledTimes(2)
	})

	it("a CoPilot before AP-2b (no level_gates) shows no gate", async () => {
		getPolicy.mockResolvedValue({ data: policy({ level_gates: undefined }) })
		const wrapper = render()
		await flushPromises()
		for (const level of [2, 3, 4]) {
			expect(wrapper.find(`[data-testid="automation-gate-${level}"]`).exists()).toBe(false)
		}
	})
})
