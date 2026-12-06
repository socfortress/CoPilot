import type { BrowserContext, Page, Route } from "@playwright/test"
import { expect, test } from "@playwright/test"
import { openCustomerSection } from "./customer-sections"
import { installMockBackend, mintToken, signIn } from "./mock-backend"

/**
 * Level 2 on a customer's AI Automation section, behind "Talon v2".
 *
 * Its artifacts (talon-analyst plan AP-6a, SPEC D105): an admin sees every level-2 artifact CoPilot
 * knows, in words, with what each is always sent with and its approval's state (approved for this
 * CoPilot or not, a definition that changed since the approval), ticks an approved one, puts level 2 on
 * shadow and saves: the PUT carries the list sorted, and the page shows CoPilot's answer. With nothing
 * approved for the CoPilot, the list says so and nothing can be ticked.
 *
 * Its single files (plan AP-6f, SPEC D107): an admin picks the files' own mode and types the globs, one
 * per line; a wrong line is named and blocks the save; the saved PUT carries both. The Decisions list
 * shows a file's path with every character visible, and where its collection is.
 *
 * `E2E_SHOTS=<dir>` saves a screenshot of each state.
 */

const DNS = "Windows.System.DNSCache"
const PREFETCH = "Windows.Forensics.Prefetch"
const NETSTAT = "Windows.Network.NetstatEnriched"
const EVTX = "Windows.EventLogs.EvtxHunter"

/** CoPilot's level-2 catalogue (`talon_catalogue.LEVEL_2_ARTIFACTS`) with the pins each is sent with. */
const CATALOGUE: Record<string, Record<string, string>> = {
	"Linux.Ssh.AuthorizedKeys": { AlsoUpload: "N" },
	"Linux.Sys.LastUserLogin": {},
	"Linux.Sys.Users": {},
	"Linux.Syslog.SSHLogin": {},
	[EVTX]: {},
	[PREFETCH]: {},
	[NETSTAT]: { DumpProcess: "N", KillProcess: "N" },
	"Windows.Persistence.PermanentWMIEvents": {},
	"Windows.Sys.Users": {},
	[DNS]: {}
}

function gate(level: number) {
	return {
		level,
		target_mode: "off",
		effective_mode: "off",
		state: "not_auto",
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
		demoted_reason: null
	}
}

interface State {
	version: number
	level2Mode: string
	level2Artifacts: string[] | null
	approved: string[] | null
	fileMode?: string
	fileGlobs?: { windows?: string[]; linux?: string[] } | null
	filesApproved?: boolean
	starts?: Record<string, unknown>[]
}

const MODES = ["off", "shadow", "propose", "auto"]
const CAPS = {
	per_alert: 2,
	per_host_hour: 6,
	per_customer_hour: 10,
	level_2_artifacts_per_alert: 1,
	files_per_alert: 1,
	files_per_customer_day: 10,
	file_bytes_per_customer_day: 524288000
}

/** CoPilot answers which stored globs its syntax refuses: here, the ones with a comma. */
function invalidGlobs(globs: State["fileGlobs"]) {
	const windows = (globs?.windows ?? []).filter(glob => glob.includes(","))
	return windows.length ? { windows } : {}
}

function policyBody(state: State) {
	const fileMode = state.fileMode ?? "off"
	return {
		success: true,
		message: "Talon automation policy retrieved",
		customer_code: "ACME",
		exists: true,
		automation_enabled: true,
		level_1_mode: "auto",
		level_2_mode: state.level2Mode,
		level_3_mode: "off",
		level_4_mode: "off",
		level_gates: [
			{ ...gate(2), target_mode: state.level2Mode, effective_mode: state.level2Mode },
			gate(3),
			gate(4)
		],
		automation_model: "claude-sonnet-5-5",
		automation_model_since: "2026-11-29T12:00:00",
		no_evidence_acknowledgement_text: "The no-evidence text.",
		level_2_artifacts: state.level2Artifacts,
		level_2_approved_artifacts: state.approved,
		file_mode: fileMode,
		file_effective_mode: MODES[Math.min(MODES.indexOf(fileMode), MODES.indexOf(state.level2Mode))],
		file_allow_globs: state.fileGlobs ?? null,
		file_invalid_globs: invalidGlobs(state.fileGlobs),
		file_collection_approved: state.filesApproved ?? false,
		caps: null,
		effective_caps: CAPS,
		cap_defaults: CAPS,
		enforced_caps: Object.keys(CAPS),
		startable_levels: [1, 2],
		service_user_assigned: true,
		risk_acknowledgement_text: "The honest risk.",
		risk_acknowledged_by_user_id: null,
		risk_acknowledged_by_username: null,
		risk_acknowledged_at: null,
		shadow_reviewed: null,
		version: state.version,
		updated_by_user_id: 1,
		updated_by_username: "admin",
		updated_at: "2026-11-29T12:00:00"
	}
}

/** `GET /talon/v2/settings/collections` as CoPilot answers it: the approval and its pin state. */
function collectionSettings(state: State, matches: Record<string, boolean | null>) {
	return {
		success: true,
		message: "Talon collection setting retrieved",
		connector_name: "Talon",
		service_username: "talon-analyst",
		service_username_configured: null,
		service_user_exists: true,
		service_user_id: 7,
		recorded_service_user_id: 7,
		allowed_artifacts: ["Windows.System.Pslist"],
		auto_run_catalogue: { "Windows.System.Pslist": {} },
		level_2_artifacts: state.approved,
		level_2_catalogue: CATALOGUE,
		level_2_definition_hashes: {},
		level_2_definitions_match: matches,
		file_collection_approved: state.filesApproved ?? false,
		file_definition_matches: state.filesApproved ? true : null,
		definition_hashes: {},
		definitions_match: { "Windows.System.Pslist": true }
	}
}

const VERDICTS = {
	success: true,
	message: "Talon verdict context retrieved",
	customer_code: "ACME",
	days: 90,
	since: "2026-09-01T12:00:00+00:00",
	reports: 0,
	testing_left_out: 0,
	undecided: 0,
	unrated: 0,
	true_positive: { Critical: 0, High: 0, Medium: 0, Low: 0, Informational: 0 },
	false_positive: { Critical: 0, High: 0, Medium: 0, Low: 0, Informational: 0 },
	verdicts: "read",
	capped: false,
	agreed: 0,
	compared: 0,
	neutral: 0
}

async function installLevel2Mock(
	context: BrowserContext,
	state: State,
	matches: Record<string, boolean | null>
): Promise<{ puts: Record<string, unknown>[] }> {
	const seen = { puts: [] as Record<string, unknown>[] }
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
				return json(route, { success: true, access_token: mintToken("admin", ["admin"]), token_type: "bearer" })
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
			if (path === "/talon/v2/automation/ACME" && method === "PUT") {
				const body = route.request().postDataJSON() as Record<string, unknown>
				seen.puts.push(body)
				state.level2Mode = body.level_2_mode as string
				state.level2Artifacts = body.level_2_artifacts as string[] | null
				state.fileMode = body.file_mode as string
				state.fileGlobs = body.file_allow_globs as State["fileGlobs"]
				state.version += 1
				return json(route, { ...policyBody(state), message: "Talon automation policy saved" })
			}
			if (path === "/talon/v2/settings/collections" && method === "GET") {
				return json(route, collectionSettings(state, matches))
			}
			if (path === "/talon/v2/automation/ACME/verdicts") return json(route, VERDICTS)
			if (path === "/talon/v2/automation/ACME/starts") {
				return json(route, {
					success: true,
					message: "",
					customer_code: "ACME",
					starts: state.starts ?? [],
					can_judge: true,
					next_before_id: null
				})
			}
			return route.fallback()
		}
	)
	return seen
}

async function openAutomation(context: BrowserContext, page: Page, state: State, matches = {}) {
	await installMockBackend(context)
	const seen = await installLevel2Mock(context, state, matches)
	await signIn(page)
	await page.goto("/customers/ACME")
	await openCustomerSection(page, "AI Automation")
	await expect(page.getByTestId("automation-level-2-artifacts")).toBeVisible({ timeout: 60_000 })
	return seen
}

function row(page: Page, name: string) {
	return page.getByTestId(`automation-level-2-artifact-${name}`)
}

function check(page: Page, name: string) {
	return page.getByTestId(`automation-level-2-artifact-${name}-check`)
}

async function shot(page: Page, name: string) {
	const dir = process.env.E2E_SHOTS
	if (!dir) return
	// The app scrolls inside its own layout, so a full-page shot is the viewport: make it tall.
	const size = page.viewportSize()
	await page.setViewportSize({ width: 1440, height: 4600 })
	await page.waitForTimeout(500)
	await page.screenshot({ path: `${dir}/${name}.png` })
	if (size) await page.setViewportSize(size)
}

test.describe("talon automation level 2's artifacts", () => {
	test("an admin ticks an approved artifact, puts level 2 on shadow and saves", async ({ context, page }) => {
		const state: State = {
			version: 3,
			level2Mode: "off",
			level2Artifacts: [DNS],
			approved: [DNS, NETSTAT, PREFETCH]
		}
		const seen = await openAutomation(context, page, state, { [DNS]: true, [NETSTAT]: false, [PREFETCH]: true })

		// Every level-2 artifact, in words, with its code name; what an approval says about each.
		await expect(page.locator('[data-testid^="automation-level-2-artifact-"][data-testid$="-check"]')).toHaveCount(
			10
		)
		await expect(row(page, DNS)).toContainText("DNS cache")
		await expect(row(page, DNS)).toContainText(DNS)
		await expect(check(page, DNS)).toHaveClass(/n-checkbox--checked/)
		await expect(page.getByTestId(`automation-level-2-artifact-${NETSTAT}-pins`)).toHaveText(
			"Always sent with DumpProcess=N, KillProcess=N."
		)
		await expect(page.getByTestId(`automation-level-2-artifact-${NETSTAT}-tag`)).toHaveText(
			"Definition changed: won't run until approved again"
		)
		await expect(page.getByTestId(`automation-level-2-artifact-${EVTX}-tag`)).toHaveText(
			"Not approved for this CoPilot"
		)
		await expect(check(page, EVTX)).toHaveClass(/n-checkbox--disabled/)
		await expect(page.getByTestId("automation-save")).toBeDisabled()
		await shot(page, "automation-level-2-list")

		await check(page, PREFETCH).click()
		await page.getByTestId("automation-level-2-shadow").click()
		await expect(page.getByTestId("automation-save")).toBeEnabled()
		await shot(page, "automation-level-2-edit")
		await page.getByTestId("automation-save").click()
		await expect.poll(() => seen.puts.length).toBe(1)
		expect(seen.puts[0]).toMatchObject({
			level_1_mode: "auto",
			level_2_mode: "shadow",
			level_3_mode: "off",
			level_4_mode: "off",
			level_2_artifacts: [PREFETCH, DNS],
			acknowledge_risk: false,
			expected_version: 3
		})
		// The page shows CoPilot's answer: both ticked, nothing left to save.
		await expect(page.getByTestId("automation-save")).toBeDisabled()
		await expect(check(page, PREFETCH)).toHaveClass(/n-checkbox--checked/)
		await expect(check(page, DNS)).toHaveClass(/n-checkbox--checked/)
		await shot(page, "automation-level-2-saved")
	})

	test("with nothing approved for the CoPilot, the list says so and nothing can be ticked", async ({
		context,
		page
	}) => {
		const state: State = { version: 0, level2Mode: "off", level2Artifacts: null, approved: null }
		await openAutomation(context, page, state)
		await expect(page.getByTestId("automation-level-2-none-approved")).toContainText(
			"No level-2 artifacts are approved for this CoPilot yet"
		)
		await expect(check(page, DNS)).toHaveClass(/n-checkbox--disabled/)
		await expect(check(page, PREFETCH)).toHaveClass(/n-checkbox--disabled/)
		// Said once, by the notice, rather than on every row.
		await expect(page.getByTestId(`automation-level-2-artifact-${DNS}-tag`)).toHaveCount(0)
		// The files' approval is another one, for files alone.
		await expect(page.getByTestId("automation-files-not-approved")).toContainText(
			"Single-file collection isn't approved for this CoPilot yet"
		)
		await shot(page, "automation-level-2-none-approved")
	})
})

const DOWNLOADS = "C:\\Users\\*\\Downloads\\**"
const SHA256 = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"

/** A single file's row in the Decisions list, as CoPilot answers it. */
function fileStart(id: number, over: Record<string, unknown>) {
	return {
		id,
		created_at: "2026-12-06T10:00:00",
		alert_id: 840,
		hostname: "WIN-ACME-01",
		velociraptor_id: "C.00000000000000a1",
		level: 2,
		mode: "shadow",
		artifact: "Generic.Collectors.File",
		parameters: null,
		file_path: "C:\\Users\\ann\\Downloads\\setup.exe",
		file_bytes: null,
		file_sha256: null,
		file_state: null,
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

test.describe("talon automation level 2's single files", () => {
	test("an admin sets the files' mode and globs: a wrong line blocks the save, then both are sent", async ({
		context,
		page
	}) => {
		const bad = "C:\\Temp\\*, D:\\*"
		const state: State = {
			version: 3,
			level2Mode: "shadow",
			level2Artifacts: [DNS],
			approved: [DNS],
			fileGlobs: { windows: [bad] },
			filesApproved: true
		}
		const seen = await openAutomation(context, page, state, { [DNS]: true })
		const windows = page.getByTestId("automation-files-windows-globs").locator("textarea").first()

		await expect(page.getByTestId("automation-files-approval")).toHaveText("Approved for this CoPilot")
		await expect(page.getByTestId("automation-files-linux-caution")).toContainText("Leave Linux empty for now.")
		await expect(page.getByTestId("automation-cap-files_per_alert")).toContainText("Enforced")
		await expect(windows).toHaveValue("")
		await expect(page.getByTestId("automation-files-windows-invalid")).toContainText(bad)

		await page.getByTestId("automation-files-auto").click()
		await expect(page.getByTestId("automation-files-runs-as")).toContainText("Runs as shadow")
		await windows.fill(`${DOWNLOADS}\nWindows\\Temp\\*`)
		await expect(page.getByTestId("automation-files-windows-error")).toHaveText(
			"Line 2 Windows\\Temp\\* must start with a drive, like C:\\"
		)
		await expect(page.getByTestId("automation-save")).toBeDisabled()
		await expect(page.getByTestId("automation-globs-invalid")).toBeVisible()
		await page.getByTestId("automation-files-never").click()
		await expect(page.getByTestId("automation-files-never-list")).toContainText("id_ed25519*")
		await shot(page, "automation-files-edit")

		await windows.fill(`${DOWNLOADS}\nC:\\Windows\\Temp\\*`)
		await page.getByTestId("automation-files-windows-invalid").getByRole("button", { name: "Remove" }).click()
		await page.getByTestId("automation-files-shadow").click()
		await expect(page.getByTestId("automation-files-runs-as")).toHaveCount(0)
		await page.getByTestId("automation-save").click()
		await expect.poll(() => seen.puts.length).toBe(1)
		expect(seen.puts[0]).toMatchObject({
			level_2_mode: "shadow",
			level_2_artifacts: [DNS],
			file_mode: "shadow",
			file_allow_globs: { windows: [DOWNLOADS, "C:\\Windows\\Temp\\*"] },
			expected_version: 3
		})
		await expect(page.getByTestId("automation-save")).toBeDisabled()
	})

	test("the Decisions list shows a file's path with every character visible, and its collection", async ({
		context,
		page
	}) => {
		const state: State = {
			version: 3,
			level2Mode: "shadow",
			level2Artifacts: null,
			approved: null,
			fileMode: "shadow",
			fileGlobs: { windows: [DOWNLOADS] },
			filesApproved: true,
			starts: [
				fileStart(4, {
					mode: "auto",
					verdict: "started",
					file_state: "collected",
					file_bytes: 184832,
					file_sha256: SHA256
				}),
				fileStart(3, { file_path: `C:\\Users\\ann\\Downloads\\invoice.pdf${" ".repeat(60)}.exe` }),
				fileStart(2, {
					file_path: `C:\\Users\\ann\\Downloads\\${"a long folder name\\".repeat(8)}\u0440ayload.exe`
				}),
				fileStart(1, {
					file_path: "C:\\Users\\ann\\Downloads\\x<U+202E>txt.exe",
					verdict: "refused",
					code: "FILE_PATH_REFUSED"
				})
			]
		}
		await openAutomation(context, page, state)
		const path = (id: number) => page.getByTestId(`automation-start-${id}-file-path`)
		await expect(path(4)).toHaveText("C:\\Users\\ann\\Downloads\\setup.exe")
		await expect(page.getByTestId("automation-start-4-file-state")).toContainText(
			"Collected into the host's data store"
		)
		await expect(page.getByTestId("automation-start-4-file-state")).toContainText(SHA256)
		await expect(path(3)).toHaveText("C:\\Users\\ann\\Downloads\\invoice.pdf⟨␠×60⟩.exe")
		await expect(path(2).getByTestId("talon-command-nonascii")).toHaveText("\u0440")
		await expect(path(1)).toHaveText("C:\\Users\\ann\\Downloads\\x<U+202E>txt.exe")
		await shot(page, "automation-files-decisions")
		// A long path's rows are cut to fit, on a phone too: its end is never out of sight to the right.
		for (const width of [1440, 390]) {
			await page.setViewportSize({ width, height: 900 })
			await expect
				.poll(() =>
					page.getByTestId("automation-start-2-file-path-box").evaluate(el => el.scrollWidth - el.clientWidth)
				)
				.toBe(0)
			await expect(page.getByTestId("automation-start-2-file-path-sideways-cue")).toHaveCount(0)
		}
	})
})
