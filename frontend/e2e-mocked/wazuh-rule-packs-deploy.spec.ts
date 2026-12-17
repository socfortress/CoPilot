import type { BrowserContext, Page, Route } from "@playwright/test"
import process from "node:process"
import { expect, test } from "@playwright/test"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * #1447 (PR D) — deploying SOCFortress packs to the Wazuh manager, and rolling a deployment back.
 *
 * The backend here plans a deploy from the chosen packs (one of them needs another pack's rule as a parent), starts
 * a deployment that runs over a few polls, keeps every deploy and rollback, and refuses a review that went stale. How a
 * deploy is planned, gated, run and undone on a real manager is `backend/tests/test_wazuh_rule_packs_deploy.py`'s and
 * `backend/tests/e2e/wazuh_rule_packs_e2e.py`'s. `E2E_SHOTS=<dir>` saves a screenshot of each state.
 */

const RELEASE = {
	sequence: 742,
	commit: "6c283d4cc55d99db30b2c060baad71c8866a0b79",
	created_at: "2026-12-14T04:43:18Z",
	key_id: "wazuh-rules-release-2026-12",
	bundle_sha256: "a".repeat(64),
	manifest_sha256: "b".repeat(64),
	stored_at: "2026-12-14T05:00:00Z",
	source: "github",
	uploaded_by: null,
	etag: '"742"',
	previous_sequence: 736,
	changed_packs: ["windows-sysmon"]
}

function file(name: string, state: string, extra: Record<string, unknown> = {}) {
	return {
		name,
		dir: "etc/rules",
		state,
		reason: null,
		installed_as: null,
		leftovers: [],
		rule_count: 12,
		disabled_rules: [],
		...extra
	}
}

function pack(id: string, title: string, state: string, files: unknown[], extra: Record<string, unknown> = {}) {
	return {
		id,
		title,
		summary: `Detections for ${title}.`,
		folder: title.replaceAll(" ", "_"),
		ranges: ["100000-100999"],
		state,
		changed_in: 742,
		changed_since_previous: false,
		ignored: false,
		rule_count: 12,
		files,
		prerequisites: [],
		review_by: [],
		readme: null,
		warnings: [],
		...extra
	}
}

const PACKS = [
	pack("windows-sysmon", "Windows Sysmon", "update_available", [file("sysmon_process_rules.xml", "outdated")], {
		changed_since_previous: true
	}),
	pack("crowdstrike", "CrowdStrike Falcon", "not_installed", [file("crowdstrike_rules.xml", "new")]),
	pack("suricata", "Suricata", "update_available", [file("suricata_rules.xml", "outdated")], { ignored: true }),
	pack("office365", "Office 365", "up_to_date", [file("office365_rules.xml", "current")])
]

// The manager's copy against the release's; a comment holds markup, to be shown as text.
const SYSMON_DIFF = `--- manager/etc/rules/sysmon_process_rules.xml
+++ release 742/etc/rules/sysmon_process_rules.xml
@@ -1,4 +1,4 @@
 <group name="sysmon,">
-  <rule id="101100" level="5">
+  <rule id="101100" level="6">
-    <!-- <img src=x onerror="window.injected = 1"> -->
     <description>Sysmon: process created</description>`

type FileAction = "add" | "update" | "rename" | "skip"

function planned(name: string, pack: string, action: FileAction, extra: Record<string, unknown> = {}) {
	return {
		name,
		dir: "etc/rules",
		pack,
		state: action === "add" ? "new" : "outdated",
		reason: null,
		disabled_rules: [],
		action,
		skip_reason: null,
		installed_as: null,
		old_names: [],
		before_sha256: action === "add" ? null : "b".repeat(64),
		after_sha256: "c".repeat(64),
		rule_count: 12,
		diff: null,
		diff_truncated: false,
		...extra
	}
}

const FILES: Record<string, ReturnType<typeof planned>> = {
	"windows-sysmon": planned("sysmon_process_rules.xml", "windows-sysmon", "update", { diff: SYSMON_DIFF }),
	crowdstrike: planned("crowdstrike_rules.xml", "crowdstrike", "add"),
	suricata: planned("suricata_rules.xml", "suricata", "update")
}

/** What the backend's plan says for these packs: CrowdStrike's rule hangs on a rule only Suricata's new release has. */
function preview(packs: string[], token: string) {
	const missingParent = packs.includes("crowdstrike") && !packs.includes("suricata")
	const parents = [
		{
			rule_id: 101120,
			file: "etc/rules/sysmon_process_rules.xml",
			owner: "deployed",
			kind: "if_sid",
			missing: ["999998"],
			code: 7617,
			blocks: false,
			provided_by: [] as string[]
		}
	]
	if (missingParent) {
		parents.push({
			rule_id: 100700,
			file: "etc/rules/crowdstrike_rules.xml",
			owner: "deployed",
			kind: "if_sid",
			missing: ["100650"],
			code: 7619,
			blocks: true,
			provided_by: ["suricata"]
		})
	}
	const files = packs.map(id => FILES[id]).filter(Boolean)
	return {
		release_sequence: 742,
		bundle_sha256: "a".repeat(64),
		selection: { packs, files: [] },
		packs: packs.map(id => ({
			id,
			title: PACKS.find(p => p.id === id)?.title ?? id,
			state: "update_available",
			prerequisites: []
		})),
		files,
		writes: files.length,
		deletes: 0,
		conflicts: [],
		parents,
		silences: [],
		high_level: [],
		level_counts: { "6": 3 },
		lists: [],
		compatibility: {
			version: "v4.14.7",
			tested: ["4.14.7"],
			tested_here: true,
			supported: true,
			note: "SOCFortress tested this release on the Wazuh version this manager runs (v4.14.7)."
		},
		clustered: false,
		nodes: ["manager"],
		blockers: missingParent ? ["1 deployed rule hangs on a rule or group that wouldn't be loaded before it."] : [],
		warnings: ["1 rule loses one of its parents (7617): Wazuh ignores that parent, and the rule still loads."],
		can_deploy: !missingParent,
		review_token: token,
		read_at: "2026-12-14T20:00:00Z"
	}
}

const STEP_NAMES = ["review", "snapshot", "write", "sync", "validate", "gate", "restart", "confirm", "check"]

interface Record_ {
	id: string
	kind: "deploy" | "rollback"
	rollback_of: string | null
	packs: string[]
	files: {
		dir: string
		name: string
		action: "write" | "delete"
		pack: string | null
		before_sha256: string | null
		after_sha256: string | null
	}[]
	polls: number
	rolled_back_by: string | null
}

async function installDeployBackend(context: BrowserContext, options: { staleOnce?: boolean } = {}) {
	const state = {
		requests: [] as string[],
		deployBodies: [] as unknown[],
		records: [] as Record_[],
		previews: 0,
		staleOnce: options.staleOnce ?? false
	}
	const json = (route: Route, body: unknown, status = 200) =>
		route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })

	function deployment(r: Record_) {
		// A run moves one step a poll, then ends; a rollback restarts the manager too.
		const done = Math.min(r.polls, STEP_NAMES.length)
		const running = done < STEP_NAMES.length
		const steps = STEP_NAMES.slice(0, Math.max(done, 1)).map((name, i) => ({
			name,
			status: name === "sync" ? "skipped" : running && i === done - 1 ? "running" : "done",
			detail: name === "sync" ? "no cluster" : "",
			at: `2026-12-14T20:0${Math.min(i, 9)}:00Z`
		}))
		const writes = r.files.filter(f => f.action === "write").length
		const verb = r.kind === "deploy" ? "Deployed" : "Rolled back"
		return {
			id: r.id,
			kind: r.kind,
			rollback_of: r.rollback_of,
			state: running ? "running" : "succeeded",
			message: running
				? "Under way."
				: `${verb}: ${writes} written, ${r.files.length - writes} deleted; analysisd restarted on manager.`,
			requested_by: "admin",
			requested_by_id: 1,
			started_at: "2026-12-14T20:01:00Z",
			finished_at: running ? null : "2026-12-14T20:03:00Z",
			heartbeat_at: "2026-12-14T20:02:00Z",
			release_sequence: r.kind === "deploy" ? 742 : null,
			release_commit: r.kind === "deploy" ? RELEASE.commit : null,
			bundle_sha256: r.kind === "deploy" ? RELEASE.bundle_sha256 : null,
			packs: r.packs,
			files: r.files,
			steps,
			nodes: ["manager"],
			clustered: false,
			load_messages: running
				? []
				: [
						"WARNING: (7617): Signature ID '999998' was not found and will be ignored in the 'if_sid' option of rule '101120'."
					],
			log_warnings: running
				? []
				: [
						"manager: WARNING: (7617): Signature ID '999998' was not found and will be ignored in the 'if_sid' option of rule '101120'."
					],
			rollback: null,
			rolled_back_by: r.rolled_back_by,
			can_roll_back: !running && r.kind === "deploy" && !r.rolled_back_by
		}
	}

	function summary(r: Record_) {
		const d = deployment(r)
		return {
			id: d.id,
			kind: d.kind,
			rollback_of: d.rollback_of,
			state: d.state,
			message: d.message,
			requested_by: d.requested_by,
			started_at: d.started_at,
			finished_at: d.finished_at,
			release_sequence: d.release_sequence,
			packs: d.packs,
			writes: r.files.filter(f => f.action === "write").length,
			deletes: r.files.filter(f => f.action === "delete").length,
			rolled_back_by: d.rolled_back_by,
			can_roll_back: d.can_roll_back
		}
	}

	await context.route(
		url => url.pathname.startsWith("/api/wazuh_rule_packs") || url.pathname === "/api/wazuh_manager/rules/files",
		async route => {
			const request = route.request()
			const method = request.method()
			const path = new URL(request.url()).pathname.replace(/^\/api/, "")
			state.requests.push(`${method} ${path}`)
			if (path === "/wazuh_manager/rules/files") {
				return json(route, { success: true, message: "", results: [], total_items: 0 })
			}
			const rest = path.replace("/wazuh_rule_packs", "")
			if (rest === "/status") {
				return json(route, {
					enabled: true,
					url: "https://raw.githubusercontent.com/socfortress/Wazuh-Rules/release/bundle.json",
					trusted_key_ids: [RELEASE.key_id],
					running: false,
					release: RELEASE,
					last_check: {
						checked_at: "2026-12-14T05:00:00Z",
						outcome: "stored",
						message: "Release 742 was stored.",
						sequence: 742,
						trigger: "scheduled"
					}
				})
			}
			if (rest === "/packs") {
				return json(route, {
					release: RELEASE,
					wazuh_tested: ["4.14.7"],
					manager: {
						reachable: true,
						error: null,
						version: "v4.14.7",
						cluster_enabled: false,
						read_at: "2026-12-14T05:01:00Z"
					},
					counts: {
						packs: 4,
						up_to_date: 1,
						update_available: 1,
						not_installed: 1,
						changed_here: 0,
						partly_installed: 0,
						unknown: 0,
						ignored: 1,
						retired_installed: 0
					},
					packs: PACKS,
					retired: [],
					local_files: [{ name: "local_rules.xml", dir: "etc/rules" }]
				})
			}
			if (rest === "/preview" && method === "POST") {
				state.previews += 1
				const body = request.postDataJSON() as { packs: string[] }
				return json(route, preview(body.packs, `${state.previews}`.padStart(64, "0")))
			}
			if (rest === "/deploy" && method === "POST") {
				const body = request.postDataJSON() as { packs: string[]; review_token: string }
				state.deployBodies.push(body)
				if (state.staleOnce) {
					state.staleOnce = false
					return json(
						route,
						{
							success: false,
							message:
								"The manager or the release changed since this review: nothing was deployed. Review the new preview.",
							preview: { ...preview(body.packs, "f".repeat(64)), writes: body.packs.length + 1 }
						},
						409
					)
				}
				const id = `20261214T2001${String(state.records.length).padStart(2, "0")}Z-0a1b2c3d`
				state.records.unshift({
					id,
					kind: "deploy",
					rollback_of: null,
					packs: body.packs,
					files: body.packs.map(p => ({
						dir: "etc/rules",
						name: FILES[p]?.name ?? `${p}.xml`,
						action: "write" as const,
						pack: p,
						before_sha256: FILES[p]?.before_sha256 ?? null,
						after_sha256: "c".repeat(64)
					})),
					polls: 0,
					rolled_back_by: null
				})
				return json(route, { deployment_id: id, message: `Deploying ${body.packs.length} file changes` }, 202)
			}
			if (rest === "/deployments") return json(route, state.records.map(summary))
			const one = rest.match(/^\/deployments\/([^/]+)$/)
			if (one) {
				const r = state.records.find(x => x.id === one[1])
				if (!r) return json(route, { success: false, message: "No such deployment." }, 404)
				r.polls += 3
				return json(route, deployment(r))
			}
			const rollback = rest.match(/^\/deployments\/([^/]+)\/rollback$/)
			if (rollback && method === "POST") {
				const original = state.records.find(x => x.id === rollback[1])
				if (!original) return json(route, { success: false, message: "No such deployment." }, 404)
				const id = `20261214T2100${String(state.records.length).padStart(2, "0")}Z-9f8e7d6c`
				original.rolled_back_by = id
				state.records.unshift({
					id,
					kind: "rollback",
					rollback_of: original.id,
					packs: original.packs,
					files: original.files.map(f =>
						f.before_sha256
							? { ...f, before_sha256: f.after_sha256, after_sha256: f.before_sha256 }
							: { ...f, action: "delete" as const, before_sha256: f.after_sha256, after_sha256: null }
					),
					polls: 0,
					rolled_back_by: null
				})
				return json(
					route,
					{ deployment_id: id, message: `Rolling back ${original.files.length} file changes` },
					202
				)
			}
			return json(route, { success: false, message: "Not mocked" }, 404)
		}
	)
	return state
}

async function shot(page: Page, name: string) {
	const dir = process.env.E2E_SHOTS
	if (!dir) return
	await page.waitForTimeout(1500)
	await page.screenshot({ path: `${dir}/${name}.png` })
}

function ticked(page: Page) {
	return page
		.locator("[data-testid^='deploy-choose-']")
		.evaluateAll(rows =>
			rows.filter(r => r.querySelector(".n-checkbox--checked")).map(r => r.getAttribute("data-testid"))
		)
}

test.describe("Deploying SOCFortress Wazuh rule packs (#1447)", () => {
	test("an admin reviews a deploy, runs it to its result, and rolls it back", async ({ context, page }) => {
		await installMockBackend(context)
		const backend = await installDeployBackend(context)
		await signIn(page)
		await page.goto("/agents/detection-rules?tab=packs")
		await expect(page.getByTestId("deployment-history")).toContainText("No deploy yet", { timeout: 60_000 })

		// Choose: the update nobody dismissed is ticked; a pack not installed yet is added by hand.
		await page.getByTestId("rule-packs-deploy").click()
		const wizard = page.getByTestId("deploy-wizard")
		await expect(wizard).toBeVisible()
		expect(await ticked(page)).toEqual(["deploy-choose-windows-sysmon"])
		await page.getByTestId("deploy-choose-crowdstrike").click()
		expect(await ticked(page)).toEqual(["deploy-choose-windows-sysmon", "deploy-choose-crowdstrike"])
		await shot(page, "deploy-choose")

		// Review: blocked by a missing parent another pack provides; adding that pack reviews again.
		await page.getByTestId("deploy-to-review").click()
		await expect(page.getByTestId("deploy-review-blockers")).toContainText("wouldn't be loaded before it")
		await expect(page.getByTestId("deploy-continue")).toBeDisabled()
		await shot(page, "deploy-review-blocked")
		await wizard.getByRole("button", { name: "Add suricata to this deploy" }).click()
		await expect(page.getByTestId("deploy-review-blockers")).toBeHidden()
		await expect(page.getByTestId("deploy-review-summary")).toHaveText("3 packs from release 742: 3 files written.")
		await expect(page.getByTestId("deploy-review-warnings")).toContainText("(7617)")
		await expect(page.getByTestId("deploy-file-crowdstrike_rules.xml")).toContainText("Add")
		await expect(page.getByTestId("deploy-file-sysmon_process_rules.xml")).toContainText("Update")

		// The diff is text: the markup in a comment is shown, never run.
		await page.getByTestId("deploy-file-sysmon_process_rules.xml").getByRole("button", { name: "Diff" }).click()
		const diff = page.getByTestId("deploy-diff-sysmon_process_rules.xml")
		await expect(diff.locator("div").filter({ hasText: 'level="6"' })).toHaveText('+  <rule id="101100" level="6">')
		await expect(diff.locator("div").filter({ hasText: "onerror" })).toHaveText(
			'-    <!-- <img src=x onerror="window.injected = 1"> -->'
		)
		expect(await page.evaluate(() => (window as unknown as { injected?: number }).injected)).toBeUndefined()
		await shot(page, "deploy-review")

		// Confirm names the restart; nothing was asked to change the manager yet.
		await page.getByTestId("deploy-continue").click()
		await expect(page.getByTestId("deploy-confirm")).toContainText("The manager restarts on 1 node")
		await expect(page.getByTestId("deploy-confirm")).toContainText(
			"3 files written for windows-sysmon, crowdstrike, suricata, from release 742."
		)
		expect(backend.requests.filter(r => r.startsWith("POST ") && !r.endsWith("/preview"))).toEqual([])
		await shot(page, "deploy-confirm")

		// Deploy exactly what was reviewed, and follow it to its result.
		await page.getByTestId("deploy-start").click()
		expect(backend.deployBodies).toEqual([
			{ packs: ["windows-sysmon", "crowdstrike", "suricata"], files: [], review_token: "2".padStart(64, "0") }
		])
		await expect(page.getByTestId("deployment-state")).toHaveText("Succeeded", { timeout: 30_000 })
		await expect(page.getByTestId("deployment-message")).toHaveText(
			"Deployed: 3 written, 0 deleted; analysisd restarted on manager."
		)
		await expect(page.getByTestId("deployment-log-warnings")).toContainText("(7617)")
		await shot(page, "deploy-result")
		await wizard.getByRole("button", { name: "Close", exact: true }).click()
		await expect(wizard).toBeHidden()

		// The deployment is listed; it opens in the URL, and rolls back after a confirm.
		const deployed = backend.records[0]?.id ?? ""
		const row = page.getByTestId(`deployment-${deployed}`)
		await expect(row).toContainText(
			"Deploy of windows-sysmon, crowdstrike, suricata · release 742 · 3 files written · by admin"
		)
		await row.click()
		await expect(page).toHaveURL(new RegExp(`[?&]deployment=${deployed}`))
		await expect(page.getByTestId("deployment-modal")).toContainText("etc/rules/crowdstrike_rules.xml")
		await shot(page, "deployment-opened")
		await page.getByTestId("deployment-rollback-open").click()
		await expect(page.getByTestId("deployment-rollback-confirm")).toContainText(
			`This puts its 3 files back as they were before ${deployed} and restarts the manager.`
		)
		await shot(page, "deployment-rollback-confirm")
		await page.getByTestId("deployment-rollback").click()
		const rollback = backend.records[0]?.id ?? ""
		expect(rollback).not.toBe(deployed)
		await expect(page).toHaveURL(new RegExp(`[?&]deployment=${rollback}`))
		await expect(page.getByTestId("deployment-state")).toHaveText("Succeeded", { timeout: 30_000 })
		await expect(page.getByTestId("deployment-message")).toHaveText(
			"Rolled back: 2 written, 1 deleted; analysisd restarted on manager."
		)
		await shot(page, "rollback-result")
		await page.keyboard.press("Escape")
		await expect(page).not.toHaveURL(/deployment=/)
		await expect(page.getByTestId(`deployment-${rollback}`)).toContainText(`Rollback of ${deployed}`)
		await expect(page.getByTestId(`deployment-${deployed}`)).toContainText("rolled back since")

		// Only the reviewed deploy and the confirmed rollback asked to change the manager.
		expect(backend.requests.filter(r => r.startsWith("POST ") && !r.endsWith("/preview"))).toEqual([
			"POST /wazuh_rule_packs/deploy",
			`POST /wazuh_rule_packs/deployments/${deployed}/rollback`
		])
	})

	test("a review that went stale goes back to the review, with the manager as it is now", async ({
		context,
		page
	}) => {
		await installMockBackend(context)
		const backend = await installDeployBackend(context, { staleOnce: true })
		await signIn(page)
		await page.goto("/agents/detection-rules?tab=packs")
		await page.getByTestId("rule-packs-deploy").click({ timeout: 60_000 })
		await page.getByTestId("deploy-to-review").click()
		await expect(page.getByTestId("deploy-review-summary")).toHaveText("1 pack from release 742: 1 file written.")
		await page.getByTestId("deploy-continue").click()
		await page.getByTestId("deploy-start").click()
		await expect(page.getByTestId("deploy-stale")).toContainText("changed since this review: nothing was deployed")
		await expect(page.getByTestId("deploy-review-summary")).toHaveText("1 pack from release 742: 2 files written.")
		await shot(page, "deploy-stale")
		expect(backend.records).toEqual([])

		// Deploying again sends the new review's token.
		await page.getByTestId("deploy-continue").click()
		await page.getByTestId("deploy-start").click()
		await expect(page.getByTestId("deployment-state")).toHaveText("Succeeded", { timeout: 30_000 })
		expect(backend.deployBodies.map(b => (b as { review_token: string }).review_token)).toEqual([
			"1".padStart(64, "0"),
			"f".repeat(64)
		])
	})

	test("the wizard fits a phone without scrolling sideways", async ({ context, page }) => {
		await installMockBackend(context)
		await installDeployBackend(context)
		await signIn(page)
		await page.setViewportSize({ width: 360, height: 780 })
		await page.goto("/agents/detection-rules?tab=packs")
		await page.getByTestId("rule-packs-deploy").click({ timeout: 60_000 })
		await page.getByTestId("deploy-to-review").click()
		await page.getByTestId("deploy-file-sysmon_process_rules.xml").getByRole("button", { name: "Diff" }).click()
		await expect(page.getByTestId("deploy-diff-sysmon_process_rules.xml")).toBeVisible()
		// The steps are a line of text on a phone, not a strip cut off at the edge.
		await expect(page.getByTestId("deploy-step")).toHaveText("Step 2 of 5: Review")
		await expect(page.getByTestId("deploy-wizard").locator(".n-steps")).toBeHidden()
		await shot(page, "deploy-phone-review")
		const overflow = await page.evaluate(() => {
			const card = document.querySelector("[data-testid='deploy-wizard']")
			const parts = {
				page: document.scrollingElement,
				card,
				content: card?.querySelector(".n-card-content") ?? null,
				review: document.querySelector("[data-testid='deploy-review']")
			}
			return Object.fromEntries(
				Object.entries(parts).map(([name, el]) => [name, el ? el.scrollWidth - el.clientWidth : "missing"])
			)
		})
		expect(overflow).toEqual({ page: 0, card: 0, content: 0, review: 0 })
	})
})
