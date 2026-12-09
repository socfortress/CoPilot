import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { openCustomerSection } from "./customer-sections"
import { ALERT_ID, installMockBackend, mintToken, signIn } from "./mock-backend"

/**
 * The agreement gate for Talon automation levels 2–4 (talon-analyst plan AP-2b, SPEC D104), behind
 * "Talon v2":
 * - an admin, on a customer's AI Automation section, reads each level's gate, turns auto on for an
 *   earned level after a confirm, and for an unearned one only once the acknowledgement is ticked,
 *   and decides on a dry run and on an automated start in the Decisions list;
 * - a responder decides on the alert's automated start from the alert's AI Analyst panel;
 * - an analyst reads the alert's automated actions, with no controls;
 * - the verdict context (D104 b) shows above the levels: CoPilot's agreement and what wasn't counted.
 * What is asserted is each write's body and what the page shows back. `E2E_SHOTS=<dir>` saves a
 * screenshot of each state.
 */

type Role = "admin" | "analyst" | "responder"

const SCOPES: Record<Role, string[]> = {
	admin: ["admin"],
	analyst: ["analyst"],
	responder: ["responder", "analyst"]
}

const NO_EVIDENCE_TEXT =
	"This level hasn't earned auto: too few of this customer's people's decisions on its actions agree with Talon yet."

function gate(level: number, over: Record<string, unknown>) {
	return {
		level,
		target_mode: "auto",
		effective_mode: "propose",
		state: "unearned",
		floor: { 2: 0.8, 3: 0.85, 4: 0.9 }[level],
		agreed: 0,
		decided: 0,
		lower_bound: 0,
		upper_bound: 1,
		earned: false,
		agreements_needed: 11,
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

function policyState() {
	return {
		version: 3,
		gates: {
			2: gate(2, {
				state: "earned",
				agreed: 11,
				decided: 11,
				lower_bound: 0.8026,
				earned: true,
				agreements_needed: 0
			}),
			3: gate(3, { agreed: 3, decided: 4, lower_bound: 0.3449, upper_bound: 0.9628, agreements_needed: 25 }),
			4: gate(4, {
				state: "demoted",
				decided: 1,
				upper_bound: 0.7302,
				should_not_have_run_marks: 1,
				agreements_needed: null,
				demoted_at: "2026-11-30T09:00:00",
				demoted_code: "SHOULD_NOT_HAVE_RUN",
				demoted_reason: "1 'should not have run' mark in the last 30 days"
			})
		} as Record<number, ReturnType<typeof gate>>
	}
}

function policyBody(state: ReturnType<typeof policyState>) {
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
		level_gates: [state.gates[2], state.gates[3], state.gates[4]],
		automation_model: "claude-sonnet-5-5",
		automation_model_since: "2026-11-29T12:00:00",
		no_evidence_acknowledgement_text: NO_EVIDENCE_TEXT,
		level_2_artifacts: null,
		file_allow_globs: null,
		caps: null,
		effective_caps: { per_alert: 2, per_host_hour: 6 },
		cap_defaults: { per_alert: 2, per_host_hour: 6 },
		enforced_caps: ["per_alert", "per_host_hour"],
		startable_levels: [1],
		service_user_assigned: true,
		risk_acknowledgement_text: "The honest risk.",
		risk_acknowledged_by_user_id: 1,
		risk_acknowledged_by_username: "admin",
		risk_acknowledged_at: "2026-11-29T12:00:00",
		shadow_reviewed: null,
		version: state.version,
		updated_by_user_id: 1,
		updated_by_username: "admin",
		updated_at: "2026-11-29T12:00:00"
	}
}

function startRow(id: number, over: Record<string, unknown>) {
	return {
		id,
		created_at: "2026-11-30T10:00:00",
		alert_id: ALERT_ID,
		hostname: "WIN-ACME-01",
		velociraptor_id: "C.00000000000000a1",
		level: 2,
		mode: "shadow",
		artifact: "Windows.System.DNSCache",
		parameters: null,
		verdict: "would_start",
		code: null,
		job_id: "copilot-inv-99-1764496800000",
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

const JOB = {
	id: "copilot-inv-99-1764496800000",
	alert_id: ALERT_ID,
	customer_code: "ACME",
	status: "completed",
	alert_type: null,
	triggered_by: "auto",
	template_used: null,
	created_at: "2026-11-30T09:59:00",
	started_at: "2026-11-30T09:59:01",
	completed_at: "2026-11-30T10:01:00",
	error_message: null,
	reports: [
		{
			id: 1,
			job_id: "copilot-inv-99-1764496800000",
			alert_id: ALERT_ID,
			customer_code: "ACME",
			severity_assessment: "High",
			summary: "An Office 365 sign-in from a new country.",
			report_markdown: "The report.",
			recommended_actions: "Reset the password.",
			created_at: "2026-11-30T10:01:00"
		}
	]
}

/** The verdict context (D104 b) as CoPilot answers it, with CoPilot's agreement already computed. */
const VERDICTS = {
	success: true,
	message: "Talon verdict context retrieved",
	customer_code: "ACME",
	days: 90,
	since: "2026-09-01T12:00:00+00:00",
	reports: 30,
	testing_left_out: 3,
	undecided: 4,
	unrated: 0,
	true_positive: { Critical: 2, High: 8, Medium: 3, Low: 2, Informational: 0 },
	false_positive: { Critical: 0, High: 1, Medium: 2, Low: 3, Informational: 3 },
	verdicts: "read",
	capped: false,
	agreed: 16,
	compared: 19,
	neutral: 5
}

interface Seen {
	promotions: unknown[]
	judgments: { id: number; body: unknown }[]
	startQueries: string[]
}

async function installGateMock(context: BrowserContext, role: Role): Promise<Seen> {
	const seen: Seen = { promotions: [], judgments: [], startQueries: [] }
	const state = policyState()
	const rows = [
		startRow(12, { level: 4, mode: "auto", verdict: "started", artifact: "Windows.System.Pslist" }),
		startRow(11, {})
	]
	const json = (route: Route, body: unknown, status = 200) =>
		route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })

	// Registered after the generic mock, so these run first; anything else falls back to it.
	await context.route(
		url => url.pathname.startsWith("/api/"),
		async route => {
			const url = new URL(route.request().url())
			const path = url.pathname.replace(/^\/api/, "")
			const method = route.request().method()

			if (path === "/auth/token" || path === "/auth/refresh") {
				return json(route, { success: true, access_token: mintToken(role, SCOPES[role]), token_type: "bearer" })
			}
			if (path === "/talon/v2/availability") {
				return json(route, { success: true, message: "on", enabled: true, run_view: false })
			}
			if (path === "/customers/ACME/full") {
				return json(route, {
					success: true,
					customer: {
						customer_code: "ACME",
						customer_name: "Acme Corp",
						contact_first_name: "A",
						contact_last_name: "B"
					}
				})
			}
			if (path === "/talon/v2/automation/ACME" && method === "GET") return json(route, policyBody(state))
			if (path === "/talon/v2/automation/ACME/verdicts" && method === "GET") return json(route, VERDICTS)
			if (path === "/talon/v2/automation/ACME/promote" && method === "POST") {
				const body = route.request().postDataJSON() as { level: number; acknowledge_no_evidence: boolean }
				seen.promotions.push(body)
				const current = state.gates[body.level]
				state.gates[body.level] = {
					...current,
					effective_mode: "auto",
					state: body.acknowledge_no_evidence ? "override" : "auto",
					override_by_username: body.acknowledge_no_evidence ? "admin" : null,
					override_at: body.acknowledge_no_evidence ? "2026-11-30T11:00:00" : null,
					demoted_at: null,
					demoted_code: null,
					demoted_reason: null
				}
				state.version += 1
				return json(route, policyBody(state))
			}
			if (path === "/talon/v2/automation/ACME/starts") {
				seen.startQueries.push(url.search)
				const alertId = url.searchParams.get("alert_id")
				const starts = alertId ? rows.filter(row => String(row.alert_id) === alertId) : rows
				return json(route, {
					success: true,
					message: "",
					customer_code: "ACME",
					starts,
					can_judge: role !== "analyst",
					next_before_id: null
				})
			}
			const judgment = /^\/talon\/v2\/automation\/starts\/(\d+)\/judgment$/.exec(path)
			if (judgment && method === "PUT") {
				const id = Number(judgment[1])
				const body = route.request().postDataJSON() as { judgment: string | null; reason: string | null }
				seen.judgments.push({ id, body })
				const index = rows.findIndex(row => row.id === id)
				rows[index] = {
					...rows[index],
					judgment: body.judgment,
					judgment_reason: body.reason,
					judged_by_username: role,
					judged_at: "2026-11-30T10:05:00"
				}
				return json(route, {
					success: true,
					message: "Judgment saved",
					start: rows[index],
					level_gate: state.gates[rows[index].level as number] ?? null
				})
			}
			if (path === `/talon/jobs/${ALERT_ID}`) return json(route, { success: true, message: "", data: JOB })
			return route.fallback()
		}
	)
	return seen
}

async function signInAs(context: BrowserContext, page: Page, role: Role) {
	await installMockBackend(context)
	const seen = await installGateMock(context, role)
	await signIn(page)
	return seen
}

/** Naive's tabs carry no ARIA tab role: find them by their own class. */
function tab(page: Page, name: string) {
	return page.locator(".n-tabs-tab", { hasText: new RegExp(`^\\s*${name}\\s*$`) })
}

async function shot(page: Page, name: string) {
	const dir = process.env.E2E_SHOTS
	if (!dir) return
	// The app scrolls inside its own layout, so a full-page shot is the viewport: make it tall.
	const size = page.viewportSize()
	await page.setViewportSize({ width: 1440, height: 3600 })
	await page.waitForTimeout(500)
	await page.screenshot({ path: `${dir}/${name}.png` })
	if (size) await page.setViewportSize(size)
}

test.describe("talon automation agreement gate", () => {
	test("an admin reads the gates, turns auto on and decides in the Decisions list", async ({ context, page }) => {
		const seen = await signInAs(context, page, "admin")
		await page.goto("/customers/ACME")
		await openCustomerSection(page, "AI Automation")
		await expect(page.getByTestId("automation-gate-2-state")).toHaveText("Earned", { timeout: 60_000 })
		await expect(page.getByTestId("automation-gate-3-state")).toHaveText("Not earned yet")
		await expect(page.getByTestId("automation-gate-4-state")).toHaveText("Demoted to propose")
		await expect(page.getByTestId("automation-gate-3-evidence")).toContainText(
			"3 of 4 decisions agreed with Talon · lower bound 0.34 · floor 0.85"
		)
		await expect(page.getByTestId("automation-gate-4-demotion")).toContainText(
			"1 'should not have run' mark in the last 30 days"
		)
		await expect(page.getByTestId("automation-start-11-agree")).toBeVisible()
		// The verdict context above the levels (D104 b): context only.
		await expect(page.getByTestId("automation-verdicts-agreement")).toHaveText(
			"16 of 19 decided alerts agreed with Talon's severity (84%)"
		)
		await expect(page.getByTestId("automation-verdicts-left-out")).toContainText(
			"Not counted: 3 reports that suspected testing, 4 alerts without a verdict yet, 5 decided alerts rated Medium."
		)
		await shot(page, "automation-gates")

		// On evidence: a confirm, then the promotion.
		await page.getByTestId("automation-gate-2-promote").click()
		await expect(page.getByTestId("automation-promote-dialog")).toBeVisible()
		await shot(page, "automation-promote-earned")
		await page.getByTestId("automation-promote-confirm").click()
		await expect
			.poll(() => seen.promotions)
			.toEqual([{ level: 2, acknowledge_no_evidence: false, expected_version: 3 }])
		await expect(page.getByTestId("automation-gate-2-state")).toHaveText("On auto (earned)")

		// Without evidence: only once the acknowledgement is ticked.
		await page.getByTestId("automation-gate-3-override").click()
		await expect(page.getByTestId("automation-promote-text")).toHaveText(NO_EVIDENCE_TEXT)
		await expect(page.getByTestId("automation-promote-confirm")).toBeDisabled()
		await shot(page, "automation-promote-override")
		await page.getByTestId("automation-promote-ack").click()
		await page.getByTestId("automation-promote-confirm").click()
		await expect
			.poll(() => seen.promotions.at(-1))
			.toEqual({
				level: 3,
				acknowledge_no_evidence: true,
				expected_version: 4
			})
		await expect(page.getByTestId("automation-gate-3-state")).toHaveText("On auto without evidence")
		await expect(page.getByTestId("automation-gate-3-overridden")).toContainText("by admin")

		// Decisions: a dry run's "Would run", an automated start's "Should not have run" with a reason.
		await page.getByTestId("automation-start-11-agree").click()
		await expect.poll(() => seen.judgments).toEqual([{ id: 11, body: { judgment: "agree", reason: null } }])
		await expect(page.getByTestId("automation-start-11-judgment")).toHaveText("Would run")
		await page.getByTestId("automation-start-12-disagree").click()
		await expect(page.getByTestId("automation-start-12-save")).toBeDisabled()
		await page.getByTestId("automation-start-12-reason-select").click()
		await page.locator(".n-base-select-option", { hasText: /^Unsafe$/ }).click()
		await shot(page, "automation-decide")
		await page.getByTestId("automation-start-12-save").click()
		await expect
			.poll(() => seen.judgments.at(-1))
			.toEqual({ id: 12, body: { judgment: "disagree", reason: "UNSAFE" } })
		await expect(page.getByTestId("automation-start-12-judgment")).toHaveText("Should not have run")
		await expect(page.getByTestId("automation-start-12-reason")).toContainText("Unsafe")
		await shot(page, "automation-decided")
	})

	test("a responder decides on the alert's automated actions from its AI Analyst panel", async ({
		context,
		page
	}) => {
		const seen = await signInAs(context, page, "responder")
		await page.goto(`/incident-management/alerts/${ALERT_ID}`)
		await tab(page, "AI Analyst").click()
		await tab(page, "Automated actions").click()
		await expect(page.getByTestId("automation-start-12-agree")).toHaveText("Appropriate", { timeout: 60_000 })
		expect(seen.startQueries.at(-1)).toContain(`alert_id=${ALERT_ID}`)
		await expect(page.getByTestId("automation-starts-filter-level")).toHaveCount(0)
		await shot(page, "automation-alert-panel")
		await page.getByTestId("automation-start-12-agree").click()
		await expect.poll(() => seen.judgments).toEqual([{ id: 12, body: { judgment: "agree", reason: null } }])
		await expect(page.getByTestId("automation-start-12-judgment")).toHaveText("Appropriate")
	})

	test("an analyst reads the alert's automated actions, with no controls", async ({ context, page }) => {
		const seen = await signInAs(context, page, "analyst")
		await page.goto(`/incident-management/alerts/${ALERT_ID}`)
		await tab(page, "AI Analyst").click()
		await tab(page, "Automated actions").click()
		await expect(page.getByTestId("automation-starts-read-only")).toBeVisible({ timeout: 60_000 })
		await expect(page.getByTestId("automation-start-12-undecided")).toHaveText("Not decided")
		await expect(page.getByTestId("automation-start-12-agree")).toHaveCount(0)
		expect(seen.judgments).toEqual([])
	})
})
