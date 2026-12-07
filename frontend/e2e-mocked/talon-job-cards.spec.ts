import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { ALERT_ID, installMockBackend, mintToken, signIn } from "./mock-backend"

/**
 * An automatic investigation's cards (talon-analyst AP-5; SPEC D106, D104), behind "Talon v2":
 * - a responder opens the alert's AI Analyst panel, Automated actions: the investigation's
 *   proposals above its automated starts, each a card "proposed by this alert's investigation" with
 *   its level, job and model; the one proposed instead of run on Auto says which rule fired, with
 *   the injection defender's banner; Deny asks for a reason from the agreement gate's list and
 *   sends it (the body asserted), and the denied card shows it; Approve confirms, saying the
 *   results don't go back into the finished investigation, and the card shows the started flow;
 * - a single file's card (talon-analyst AP-6b, SPEC D107) shows its path with every character
 *   visible, in the confirm too; approved, it says where the file is until it is collected;
 * - an admin's Approvals tab lists a card tagged with its level and linked to its alert; the row
 *   opens the card, which names the alert's investigation; the link opens the alert.
 * What is asserted is each write's body and what the page shows back. `E2E_SHOTS=<dir>` saves a
 * screenshot of each state.
 */

type Role = "admin" | "responder"

const SCOPES: Record<Role, string[]> = {
	admin: ["admin"],
	responder: ["responder", "analyst"]
}

const JOB_ID = "copilot-inv-99-1764496800000"
const DOWNGRADED = "5d2e8f1a-3b4c-4d5e-8f6a-7b8c9d0e1f2a"
const LEVEL_1 = "6e3f9a2b-4c5d-4e6f-9a7b-8c9d0e1f2a3b"
const FILE = "7f4a0b3c-5d6e-4f7a-8b8c-9d0e1f2a3b4c"
/** Spaces push `.exe` away, as a real lure does. */
const FILE_PATH = `C:\\Users\\bob\\Downloads\\invoice.pdf${" ".repeat(40)}.exe`
const FILE_SHA256 = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"

function naiveUtc(hours: number) {
	return new Date(Date.now() + hours * 3600_000).toISOString().slice(0, 19)
}

type CardRecord = Record<string, unknown>

/** A card as CoPilot's `ActionOut` answers it: a collection bound to the job, no thread. */
function card(id: string, over: CardRecord = {}, provenance: CardRecord = {}): CardRecord {
	return {
		id,
		thread_id: null,
		job_id: JOB_ID,
		alert_id: ALERT_ID,
		level: 2,
		model: "claude-sonnet-5-5",
		customer_code: "ACME",
		requester_user_id: "talon-investigation",
		requester_username: null,
		action: "collect_artifact",
		side_effect: "endpoint-action",
		executes_through: "POST /api/artifacts/collect",
		target: {
			customer_code: "ACME",
			agent_id: "001",
			velociraptor_id: "C.1234567890abcdef",
			hostname: "WIN-DC01",
			os: "windows"
		},
		args: {
			hostname: "WIN-DC01",
			velociraptor_id: "C.1234567890abcdef",
			artifact_name: "Windows.System.DNSCache",
			parameters: { env: [] }
		},
		reason: "The sign-in came from a rare domain <b>check it</b>; the DNS cache shows whether the host resolved it.",
		links: false,
		provenance: {
			untrusted_seen: false,
			injection_detected: false,
			review_signal: false,
			unscanned_chars: 0,
			injection_detections: 0,
			catalogue_note: "The host's DNS resolver cache.",
			source: "investigation",
			alert_id: ALERT_ID,
			level: 2,
			endpoint_collection_id: "ec-1",
			downgraded_from: null,
			downgrade: null,
			model: "claude-sonnet-5-5",
			...provenance
		},
		talon_status: "pending",
		state: "pending",
		state_reason: null,
		expired: false,
		expires_at: naiveUtc(23),
		expires_in_seconds: 23 * 3600,
		result_due_by: null,
		created_at: naiveUtc(-1),
		decision: null,
		approver_user_id: null,
		approver_username: null,
		decided_at: null,
		deny_reason: null,
		execution_result: null,
		executed_at: null,
		outcome_reported: false,
		can_decide: true,
		is_requester: false,
		...over
	}
}

const JOB = {
	id: JOB_ID,
	alert_id: ALERT_ID,
	customer_code: "ACME",
	status: "completed",
	alert_type: null,
	triggered_by: "auto",
	template_used: null,
	created_at: "2026-12-02T09:59:00",
	started_at: "2026-12-02T09:59:01",
	completed_at: "2026-12-02T10:01:00",
	error_message: null,
	reports: [
		{
			id: 1,
			job_id: JOB_ID,
			alert_id: ALERT_ID,
			customer_code: "ACME",
			severity_assessment: "High",
			summary: "An Office 365 sign-in from a new country.",
			report_markdown: "The report.",
			recommended_actions: "Reset the password.",
			created_at: "2026-12-02T10:01:00"
		}
	]
}

const START = {
	id: 31,
	created_at: "2026-12-02T10:00:00",
	alert_id: ALERT_ID,
	hostname: "WIN-DC01",
	velociraptor_id: "C.1234567890abcdef",
	level: 1,
	mode: "auto",
	artifact: "Windows.System.Pslist",
	parameters: null,
	verdict: "started",
	code: null,
	job_id: JOB_ID,
	trigger_source: "pipeline",
	model: "claude-sonnet-5-5",
	judgeable: true,
	judgment: null,
	judgment_reason: null,
	judged_by_username: null,
	judged_at: null
}

interface Seen {
	denials: { id: string; body: unknown }[]
	approvals: string[]
	alertQueries: string[]
}

async function installCardsMock(context: BrowserContext, role: Role, file = false): Promise<Seen> {
	const seen: Seen = { denials: [], approvals: [], alertQueries: [] }
	const fileCard = card(
		FILE,
		{
			action: "collect_endpoint_file",
			args: { hostname: "WIN-DC01", velociraptor_id: "C.1234567890abcdef", file_path: FILE_PATH },
			reason: "The program the alert says ran.",
			file: null
		},
		{ catalogue_note: undefined, file_source: "data_win_eventdata_image" }
	)
	const records = new Map<string, CardRecord>([
		...(file ? ([[FILE, fileCard]] as [string, CardRecord][]) : []),
		[
			DOWNGRADED,
			card(DOWNGRADED, {}, { downgraded_from: "auto", downgrade: "flagged", injection_detected: true, untrusted_seen: true })
		],
		[
			LEVEL_1,
			card(
				LEVEL_1,
				{
					level: 1,
					created_at: naiveUtc(-2),
					args: {
						hostname: "WIN-DC01",
						velociraptor_id: "C.1234567890abcdef",
						artifact_name: "Windows.Network.Netstat",
						parameters: { env: [] }
					},
					reason: "Which connections the host holds now."
				},
				{ level: 1, catalogue_note: "The host's network connections." }
			)
		]
	])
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
			if (path === `/talon/jobs/${ALERT_ID}`) return json(route, { success: true, message: "", data: JOB })
			if (path === "/talon/v2/automation/ACME/starts") {
				return json(route, {
					success: true,
					message: "",
					customer_code: "ACME",
					starts: [START],
					can_judge: true,
					next_before_id: null
				})
			}
			if (path === "/talon/actions" && method === "GET") {
				const scope = url.searchParams.get("scope")
				const all = [...records.values()]
				if (scope === "alert") {
					seen.alertQueries.push(url.search)
					const alert = Number(url.searchParams.get("alert_id"))
					return json(route, { success: true, message: "", actions: all.filter(r => r.alert_id === alert) })
				}
				const actions = scope === "pending" ? all.filter(r => r.state === "pending") : []
				return json(route, { success: true, message: "", actions })
			}
			const one = /^\/talon\/actions\/([0-9a-f-]{36})(?:\/(approve|deny))?$/.exec(path)
			if (one && records.has(one[1])) {
				const [, id, decision] = one
				const current = records.get(id) as CardRecord
				if (!decision && method === "GET") {
					const collecting = (current.file as { file_state?: string } | null)?.file_state === "pending"
					if (collecting) {
						// The finisher has stored it by the next read.
						records.set(id, {
							...current,
							file: {
								start_id: 41,
								file_state: "collected",
								file_bytes: 52_224,
								file_sha256: FILE_SHA256,
								code: null
							}
						})
					}
					return json(route, { success: true, message: "Action retrieved", action: records.get(id) })
				}
				if (decision === "deny" && method === "POST") {
					const body = route.request().postDataJSON() as { reason?: string } | null
					seen.denials.push({ id, body })
					const denied = {
						...current,
						state: "denied",
						talon_status: "denied",
						decision: "deny",
						deny_reason: body?.reason ?? null,
						approver_user_id: 5,
						approver_username: role,
						decided_at: naiveUtc(0),
						can_decide: false
					}
					records.set(id, denied)
					return json(route, { success: true, message: "Action denied", action: denied })
				}
				if (decision === "approve" && method === "POST") {
					seen.approvals.push(id)
					const executed = {
						...current,
						state: "executed",
						talon_status: "executed",
						decision: "approve",
						approver_user_id: 5,
						approver_username: role,
						decided_at: naiveUtc(0),
						execution_result: {
							success: true,
							message: "Collection started",
							flow_id: "F.CARD1",
							client_id: "C.1234567890abcdef",
							artifact: "Windows.Network.Netstat"
						},
						executed_at: naiveUtc(0),
						file: id === FILE ? { start_id: 41, file_state: "pending", code: null } : null,
						outcome_reported: true,
						can_decide: false
					}
					records.set(id, executed)
					return json(route, { success: true, message: "Action executed", action: executed })
				}
			}
			return route.fallback()
		}
	)
	return seen
}

async function signInAs(context: BrowserContext, page: Page, role: Role, file = false) {
	await installMockBackend(context)
	const seen = await installCardsMock(context, role, file)
	await signIn(page)
	return seen
}

/** Naive's tabs carry no ARIA tab role: find them by their own class. */
function tab(page: Page, name: string | RegExp) {
	return page.locator(".n-tabs-tab", { hasText: typeof name === "string" ? new RegExp(`^\\s*${name}\\s*$`) : name })
}

function cardOf(page: Page, id: string) {
	return page.locator(`[data-testid="talon-approval-card"][data-approval-id="${id}"]`)
}

async function shot(page: Page, name: string) {
	const dir = process.env.E2E_SHOTS
	if (!dir) return
	// The app scrolls inside its own layout, so a full-page shot is the viewport: make it tall.
	const size = page.viewportSize()
	await page.setViewportSize({ width: 1440, height: 2600 })
	await page.waitForTimeout(500)
	await page.screenshot({ path: `${dir}/${name}.png` })
	if (size) await page.setViewportSize(size)
}

test.describe("talon investigation cards", () => {
	test("a responder decides the alert's investigation cards: a denial with its reason, an approval", async ({
		context,
		page
	}) => {
		const seen = await signInAs(context, page, "responder")
		await page.goto(`/incident-management/alerts/${ALERT_ID}`)
		await tab(page, "AI Analyst").click()
		await tab(page, "Automated actions").click()

		const section = page.getByTestId("talon-investigation-cards")
		const down = cardOf(page, DOWNGRADED)
		await expect(down.getByTestId("talon-approval-status")).toHaveText("Waiting for a decision", {
			timeout: 60_000
		})
		expect(seen.alertQueries.at(-1)).toBe(`?scope=alert&alert_id=${ALERT_ID}`)
		// The investigation's proposals come above its automated starts.
		await expect(page.getByTestId("automation-start-31")).toBeVisible()
		const above = await section.evaluate(el => {
			const starts = document.querySelector('[data-testid="automation-starts"]')
			return !!starts && !!(el.compareDocumentPosition(starts) & Node.DOCUMENT_POSITION_FOLLOWING)
		})
		expect(above).toBe(true)
		await expect(section.getByTestId("talon-approval-card")).toHaveCount(2)

		await expect(down.getByTestId("talon-approval-origin")).toHaveText(
			"proposed by this alert's investigation, decided in CoPilot"
		)
		await expect(down.getByTestId("talon-approval-level")).toHaveText("Level 2")
		await expect(down.getByTestId("talon-approval-downgrade")).toHaveAttribute("data-rule", "flagged")
		await expect(down.getByTestId("talon-approval-downgrade")).toContainText(
			"Proposed instead of run on Auto: this investigation read text the injection defender flagged"
		)
		await expect(down.getByTestId("talon-approval-provenance")).toHaveAttribute("data-flag", "injection_detected")
		await expect(down.getByTestId("talon-approval-reason-text")).toHaveText(
			"The sign-in came from a rare domain <b>check it</b>; the DNS cache shows whether the host resolved it."
		)
		await expect(down.locator("b")).toHaveCount(0)
		await expect(down.getByTestId("talon-approval-job")).toContainText(JOB_ID)
		await expect(down.getByTestId("talon-approval-model")).toContainText("claude-sonnet-5-5")
		await expect(down.getByTestId("talon-approval-withdraw")).toHaveCount(0)
		await expect(down.getByTestId("talon-approval-evidence")).toContainText("evidence for level 2's automation")
		await shot(page, "investigation-cards")

		// Deny takes a reason from the gate's list; nothing is sent before one is picked.
		await down.getByTestId("talon-approval-deny").click()
		await expect(down.getByTestId("talon-approval-deny-confirm")).toBeDisabled()
		await down.getByTestId("talon-approval-deny-reason-select").click()
		await expect(page.locator(".n-base-select-group-header", { hasText: "Counts neither way" })).toBeVisible()
		await page.locator(".n-base-select-option", { hasText: /^Not needed$/ }).click()
		await shot(page, "investigation-card-deny")
		expect(seen.denials).toEqual([])
		await down.getByTestId("talon-approval-deny-confirm").click()
		await expect.poll(() => seen.denials).toEqual([{ id: DOWNGRADED, body: { reason: "NOT_NEEDED" } }])
		await expect(down.getByTestId("talon-approval-status")).toHaveText("Denied")
		await expect(down.getByTestId("talon-approval-deny-reason")).toHaveText("Reason: Not needed")
		await expect(down.getByTestId("talon-approval-actions")).toHaveCount(0)

		// Approve confirms first; the results don't go back into the finished investigation.
		const level1 = cardOf(page, LEVEL_1)
		await expect(level1.getByTestId("talon-approval-level")).toHaveText("Level 1")
		await expect(level1.getByTestId("talon-approval-evidence")).toHaveText(
			"Level 1 has no agreement gate: your decision is recorded and counts for nothing else."
		)
		await level1.getByTestId("talon-approval-approve").click()
		const confirm = page.getByTestId("talon-approval-confirm-text")
		await expect(confirm).toContainText(
			"Approve: collect Windows.Network.Netstat on WIN-DC01 (agent 001) for customer ACME"
		)
		await expect(confirm).toContainText("The investigation has already ended, so the results don't go into its report")
		await shot(page, "investigation-card-confirm")
		expect(seen.approvals).toEqual([])
		await page.getByTestId("talon-approval-confirm-run").click()
		await expect.poll(() => seen.approvals).toEqual([LEVEL_1])
		await expect(level1.getByTestId("talon-approval-status")).toHaveText("Executed")
		await expect(level1.getByTestId("talon-approval-flow")).toHaveText("Velociraptor flow F.CARD1")
		await shot(page, "investigation-cards-decided")
	})

	test("a single file's card: its whole path, the confirm, and where the file is", async ({ context, page }) => {
		const seen = await signInAs(context, page, "responder", true)
		await page.goto(`/incident-management/alerts/${ALERT_ID}`)
		await tab(page, "AI Analyst").click()
		await tab(page, "Automated actions").click()

		const file = cardOf(page, FILE)
		await expect(file.getByTestId("talon-approval-title")).toHaveText("Collect a file from the endpoint", {
			timeout: 60_000
		})
		const shown = "C:\\Users\\bob\\Downloads\\invoice.pdf⟨␠×40⟩.exe"
		await expect(file.getByTestId("talon-approval-file-path")).toHaveText(shown)
		await expect(file.getByTestId("talon-approval-file-whitespace")).toContainText("1 run of 4 or more spaces")
		await expect(file.getByTestId("talon-approval-file-source")).toContainText("Named by data_win_eventdata_image")
		await shot(page, "investigation-card-file")

		await file.getByTestId("talon-approval-approve").click()
		const confirm = page.getByTestId("talon-approval-confirm-text")
		await expect(confirm).toContainText("Approve: collect one file from WIN-DC01 (agent 001) for customer ACME")
		await expect(confirm.getByTestId("talon-approval-confirm-file-path")).toHaveText(shown)
		await shot(page, "investigation-card-file-confirm")
		expect(seen.approvals).toEqual([])
		await page.getByTestId("talon-approval-confirm-run").click()
		await expect.poll(() => seen.approvals).toEqual([FILE])
		await expect(file.getByTestId("talon-approval-file-state")).toHaveText("The file: Being collected")
		// The page's poll reads the card again until the file is stored.
		await expect(file.getByTestId("talon-approval-file-state")).toContainText("Collected into the host's data store", {
			timeout: 45_000
		})
		await expect(file.getByTestId("talon-approval-file-state")).toContainText(FILE_SHA256)
		await shot(page, "investigation-card-file-collected")
	})

	test("an admin's Approvals tab lists a card with its level and its alert", async ({ context, page }) => {
		await signInAs(context, page, "admin")
		await page.goto("/ai-analyst")
		await tab(page, /Approvals/).click()
		const row = page.locator(`[data-testid="talon-approvals-row"][data-approval-id="${DOWNGRADED}"]`)
		await expect(row.getByTestId("talon-approvals-row-origin")).toHaveText("Investigation · level 2", {
			timeout: 60_000
		})
		await expect(row.getByTestId("talon-approvals-row-target")).toHaveText("WIN-DC01")
		await expect(row.getByTestId("talon-approvals-row-alert")).toHaveText(`alert #${ALERT_ID}`)
		await shot(page, "approvals-tab-card")

		// The row opens the card, which names the alert's investigation.
		await row.getByTestId("talon-approvals-row-target").click()
		const modalCard = page.getByTestId("talon-approvals-modal").getByTestId("talon-approval-card")
		await expect(modalCard.getByTestId("talon-approval-origin")).toHaveText(
			`proposed by the investigation of Alert #${ALERT_ID}, decided in CoPilot`
		)
		await page.keyboard.press("Escape")
		await expect(page.getByTestId("talon-approvals-modal")).toHaveCount(0)

		// The link opens the alert, not the card.
		await row.getByTestId("talon-approvals-row-alert").click()
		await expect(page).toHaveURL(new RegExp(`/incident-management/alerts/${ALERT_ID}$`))
	})
})
