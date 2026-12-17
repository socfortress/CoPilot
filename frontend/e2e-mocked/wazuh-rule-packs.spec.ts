import type { BrowserContext, Page, Route } from "@playwright/test"
import { Buffer } from "node:buffer"
import process from "node:process"
import { expect, test } from "@playwright/test"
import { installMockBackend, mintToken, signIn } from "./mock-backend"

/**
 * #1447 — the SOCFortress Wazuh rule packs on the Detection Rules page, for admins.
 *
 * The backend here holds one stored release and its packs as CoPilot compared them with the manager's files,
 * keeps a pack's dismissal, and answers a check, an upload and a file's diff. How a release is verified, stored
 * and compared is `backend/tests/test_wazuh_rule_packs.py`'s. `E2E_SHOTS=<dir>` saves a screenshot of each
 * state, to look at the layout.
 */

type FileState = "new" | "current" | "outdated" | "changed_here" | "renamed" | "owned_elsewhere" | "unknown"

function file(name: string, state: FileState, extra: Record<string, unknown> = {}) {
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

function pack(id: string, title: string, state: string, extra: Record<string, unknown> = {}) {
	return {
		id,
		title,
		summary: `Detections for ${title}.`,
		folder: title.replaceAll(" ", "_"),
		ranges: ["100000-100999"],
		state,
		changed_in: 730,
		changed_since_previous: false,
		ignored: false,
		rule_count: 12,
		files: [file(`${id}_rules.xml`, state === "up_to_date" ? "current" : "outdated")],
		prerequisites: [],
		review_by: [],
		readme: null,
		warnings: [],
		...extra
	}
}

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

const MISP_BLOCK = `<integration>
  <name>custom-misp</name>
  <group>sysmon_event1,sysmon_event3,sysmon_event6</group>
  <alert_format>json</alert_format>
</integration>`

function packs() {
	return [
		pack("office365", "Office 365", "up_to_date", { rule_count: 54 }),
		pack("windows-sysmon", "Windows Sysmon", "update_available", {
			summary: "Process, network and file events from Sysmon on Windows endpoints, mapped to MITRE ATT&CK.",
			ranges: ["101100-101399"],
			changed_in: 742,
			changed_since_previous: true,
			rule_count: 189,
			files: [
				file("sysmon_process_rules.xml", "outdated", { rule_count: 120 }),
				file("sysmon_network_rules.xml", "current", { rule_count: 66 }),
				file("sysmon_sensor_health_rules.xml", "owned_elsewhere", { rule_count: 3 })
			]
		}),
		pack("misp", "MISP", "changed_here", {
			summary: "Alerts on the MISP integration's matches.",
			ranges: ["100620-100629"],
			rule_count: 4,
			files: [file("100620-misp.xml", "changed_here", { reason: "edited", rule_count: 4 })],
			prerequisites: [
				{
					kind: "integration",
					text: "Wazuh sends Sysmon events to the custom-misp script: add this block to ossec.conf and set your MISP address and key in the script.",
					rules: null,
					snippet: MISP_BLOCK
				}
			],
			review_by: [{ group: "misp", date: "2027-06-30" }]
		}),
		pack("auditd", "Auditd", "changed_here", {
			files: [
				file("200100-auditd_rules.xml", "changed_here", { reason: "rules_disabled", disabled_rules: [200110] })
			]
		}),
		pack("crowdstrike", "CrowdStrike Falcon", "not_installed", {
			files: [file("crowdstrike_rules.xml", "new", { rule_count: 31 })]
		}),
		pack("suricata", "Suricata", "update_available", { changed_in: 738, ignored: true })
	]
}

// The manager's copy against the release's, as the backend writes it; a comment holds markup, to be shown as text.
const MISP_DIFF = `--- manager/etc/rules/100620-misp.xml
+++ release 742/etc/rules/100620-misp.xml
@@ -1,5 +1,5 @@
 <group name="misp,">
-  <rule id="100620" level="12">
+  <rule id="100620" level="10">
     <field name="integration">misp</field>
-    <!-- <img src=x onerror="window.injected = 1"> -->
     <description>MISP: IoC found in threat intel</description>`

async function installPacksBackend(context: BrowserContext) {
	const state = {
		packs: packs(),
		requests: [] as string[],
		lastCheck: {
			checked_at: "2026-12-14T05:00:00Z",
			outcome: "stored",
			message: "Release 742 was stored.",
			sequence: 742,
			trigger: "scheduled"
		},
		upload: ""
	}
	const json = (route: Route, body: unknown, status = 200) =>
		route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })

	function overview() {
		const count = (s: string) => state.packs.filter(p => p.state === s).length
		return {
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
				packs: state.packs.length,
				up_to_date: count("up_to_date"),
				update_available: state.packs.filter(p => p.state === "update_available" && !p.ignored).length,
				not_installed: count("not_installed"),
				changed_here: count("changed_here"),
				partly_installed: count("partly_installed"),
				unknown: count("unknown"),
				ignored: state.packs.filter(p => p.ignored).length,
				retired_installed: 1
			},
			packs: state.packs,
			retired: [{ name: "600200-windows_legacy_rules.xml", dir: "etc/rules", released_content: true }],
			local_files: [
				{ name: "local_rules.xml", dir: "etc/rules" },
				{ name: "local_decoder.xml", dir: "etc/decoders" }
			]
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
				return json(route, {
					success: true,
					message: "",
					results: [{ filename: "local_rules.xml", relative_dirname: "etc/rules", status: "enabled" }],
					total_items: 1
				})
			}
			const rest = path.replace("/wazuh_rule_packs", "")
			if (rest === "/status") {
				return json(route, {
					enabled: true,
					url: "https://raw.githubusercontent.com/socfortress/Wazuh-Rules/release/bundle.json",
					trusted_key_ids: [RELEASE.key_id],
					running: false,
					release: RELEASE,
					last_check: state.lastCheck
				})
			}
			if (rest === "/packs") return json(route, overview())
			if (rest === "/deployments") return json(route, [])
			if (rest === "/sync" && method === "POST") {
				state.lastCheck = {
					checked_at: "2026-12-14T05:30:00Z",
					outcome: "up_to_date",
					message: "Release 742 is still the newest.",
					sequence: 742,
					trigger: "manual"
				}
				return json(route, state.lastCheck)
			}
			if (rest === "/bundle" && method === "POST") {
				state.upload = request.postDataBuffer()?.toString("utf8") ?? ""
				return json(
					route,
					{ success: false, message: "Release 736 is older than the stored release 742: refused." },
					400
				)
			}
			const ignore = rest.match(/^\/packs\/([^/]+)\/ignore$/)
			if (ignore) {
				const target = state.packs.find(p => p.id === ignore[1])
				if (!target) return json(route, { success: false, message: "No such pack." }, 404)
				target.ignored = method === "POST"
				return json(route, { pack_id: target.id, ignored: target.ignored, changed_in: target.changed_in })
			}
			const diff = rest.match(/^\/packs\/([^/]+)\/files\/([^/]+)\/diff$/)
			if (diff) {
				const name = decodeURIComponent(diff[2] ?? "")
				if (name === "crowdstrike_rules.xml") {
					return json(route, {
						name,
						dir: "etc/rules",
						state: "new",
						installed_as: null,
						diff: null,
						truncated: false,
						release_content: '<group name="crowdstrike,">\n  <rule id="100700" level="3">\n'
					})
				}
				return json(route, {
					name,
					dir: "etc/rules",
					state: "changed_here",
					installed_as: null,
					diff: MISP_DIFF,
					truncated: false,
					release_content: null
				})
			}
			return json(route, { success: false, message: "Not mocked" }, 404)
		}
	)
	return state
}

const row = (page: Page, id: string) => page.getByTestId(`pack-${id}`)

async function shot(page: Page, name: string) {
	const dir = process.env.E2E_SHOTS
	if (!dir) return
	// Long enough for the app's own loading overlay to fade out.
	await page.waitForTimeout(1500)
	await page.screenshot({ path: `${dir}/${name}.png` })
}

test.describe("SOCFortress Wazuh rule packs (#1447)", () => {
	test("an admin compares the packs with the manager, and nothing here changes it", async ({ context, page }) => {
		await installMockBackend(context)
		const backend = await installPacksBackend(context)
		await signIn(page)
		await page.goto("/agents/detection-rules?tab=packs")

		await expect(page.locator(".n-tabs-tab--active")).toHaveText("SOCFortress packs", { timeout: 60_000 })
		await expect(page.getByText("SOCFortress release 742")).toBeVisible()
		await expect(page.getByTestId("rule-packs-release")).toHaveText(
			/^Published \S.*, fetched from GitHub on \S.* · commit\s*6c283d4cc55d$/
		)
		await expect(page.getByTestId("rule-packs-note")).toContainText(
			"The manager runs Wazuh 4.14.7. This release was tested on Wazuh 4.14.7."
		)
		await expect(page.getByTestId("deployment-history")).toContainText("No deploy yet")

		// Updates first, dismissed ones after them, then the rest by state.
		const ids = page.locator("[data-testid^='pack-']:is(button)")
		await expect(ids).toHaveCount(6)
		expect(await ids.evaluateAll(rows => rows.map(r => r.getAttribute("data-testid")))).toEqual([
			"pack-windows-sysmon",
			"pack-suricata",
			"pack-auditd",
			"pack-misp",
			"pack-crowdstrike",
			"pack-office365"
		])
		await expect(row(page, "windows-sysmon")).toContainText("Update available")
		await expect(row(page, "windows-sysmon")).toContainText("New in this release")
		await expect(row(page, "suricata")).toContainText("Dismissed")
		await expect(row(page, "misp")).toContainText("Changed on this manager")
		await expect(page.getByText("600200-windows_legacy_rules.xml")).toBeVisible()
		await expect(page.getByText("local_rules.xml, local_decoder.xml")).toBeVisible()
		await shot(page, "rule-packs-list")

		await page.getByRole("button", { name: /^Updates\s*1$/ }).click()
		await expect(ids).toHaveCount(1)
		await page.getByRole("button", { name: /^All\s*6$/ }).click()
		await page.getByPlaceholder("Search packs").fill("crowd")
		await expect(ids).toHaveCount(1)
		await page.getByPlaceholder("Search packs").fill("")

		// A pack opens in the URL: Back would close it.
		await row(page, "misp").click()
		await expect(page).toHaveURL(/[?&]pack=misp/)
		const drawer = page.locator(".n-drawer")
		await expect(drawer).toContainText("etc/rules/100620-misp.xml")
		await expect(drawer).toContainText("Edited on this manager: never replaced")
		await expect(drawer.locator("pre")).toHaveText(MISP_BLOCK)
		await expect(drawer).toContainText("To review: misp by 2027-06-30")
		await shot(page, "rule-packs-pack")

		await drawer.getByRole("button", { name: "Diff" }).click()
		const diff = page.getByTestId("pack-file-diff")
		await expect(
			page.getByText("Lines marked − are the manager's copy, lines marked + the release's.")
		).toBeVisible()
		// A line each, exactly as the diff has it: the added one green, the removed one red, markup as text.
		const added = diff.locator("div").filter({ hasText: 'level="10"' })
		await expect(added).toHaveText('+  <rule id="100620" level="10">')
		await expect(added).toHaveClass(/text-success/)
		const removed = diff.locator("div").filter({ hasText: "onerror" })
		await expect(removed).toHaveText('-    <!-- <img src=x onerror="window.injected = 1"> -->')
		await expect(removed).toHaveClass(/text-error/)
		expect(await page.evaluate(() => (window as unknown as { injected?: number }).injected)).toBeUndefined()
		await shot(page, "rule-packs-diff")
		await page.keyboard.press("Escape")
		await expect(diff).toBeHidden()
		await page.keyboard.press("Escape")
		await expect(page).not.toHaveURL(/pack=/)

		// A file not on the manager yet is shown whole.
		await row(page, "crowdstrike").click()
		await drawer.getByRole("button", { name: "View" }).click()
		await expect(diff.locator("div")).toHaveText(['<group name="crowdstrike,">', '  <rule id="100700" level="3">'])
		await expect(page.getByText("Lines marked")).toBeHidden()
		await page.keyboard.press("Escape")
		await expect(diff).toBeHidden()
		await page.keyboard.press("Escape")
		await expect(page).not.toHaveURL(/pack=/)

		// Dismissing an update keeps it listed, after the waiting ones.
		await row(page, "windows-sysmon").click()
		await drawer.getByRole("button", { name: "Dismiss until it changes again" }).click()
		await expect(drawer.getByRole("button", { name: "Show the update again" })).toBeVisible()
		expect(backend.requests).toContain("POST /wazuh_rule_packs/packs/windows-sysmon/ignore")
		await page.keyboard.press("Escape")
		await expect(page.getByRole("button", { name: /^Updates\s*0$/ })).toBeVisible()
		await expect(row(page, "windows-sysmon")).toContainText("Dismissed")

		await page.getByRole("button", { name: "Check now" }).click()
		await expect(page.getByText("Release 742 is still the newest.").first()).toBeVisible()
		expect(backend.requests).toContain("POST /wazuh_rule_packs/sync")

		// An air-gapped CoPilot uploads the release; an earlier one is refused and said so.
		await page.locator("input[type=file]").setInputFiles({
			name: "bundle.json",
			mimeType: "application/json",
			buffer: Buffer.from('{"bundle_format":"socfortress-wazuh-rules-bundle/1"}')
		})
		await expect(page.getByText("Release 736 is older than the stored release 742: refused.")).toBeVisible()
		expect(backend.upload).toContain('filename="bundle.json"')
		expect(backend.upload).toContain("socfortress-wazuh-rules-bundle/1")
		await shot(page, "rule-packs-after")

		// Nothing in all this asked to change the manager.
		expect(backend.requests.filter(r => !r.startsWith("GET ") && !r.includes("/wazuh_rule_packs/"))).toEqual([])
	})

	test("fits a phone without scrolling sideways", async ({ context, page }) => {
		await installMockBackend(context)
		await installPacksBackend(context)
		await signIn(page)
		await page.setViewportSize({ width: 360, height: 780 })
		const overflow = () =>
			page.evaluate(() =>
				[...document.querySelectorAll("[data-testid='rule-packs'], .n-drawer-body-content-wrapper")].map(
					el => el.scrollWidth - el.clientWidth
				)
			)

		await page.goto("/agents/detection-rules?tab=packs")
		await expect(row(page, "windows-sysmon")).toBeVisible({ timeout: 60_000 })
		await shot(page, "rule-packs-phone-list")
		expect(await overflow()).toEqual([0])

		await row(page, "windows-sysmon").click()
		await expect(page.locator(".n-drawer")).toContainText("sysmon_sensor_health_rules.xml")
		await shot(page, "rule-packs-phone-pack")
		expect(await overflow()).toEqual([0, 0])
	})

	test("an analyst gets the rule files only, and the packs are never asked for", async ({ context, page }) => {
		await installMockBackend(context)
		const backend = await installPacksBackend(context)
		await context.route(
			url => url.pathname === "/api/auth/token" || url.pathname === "/api/auth/refresh",
			route =>
				route.fulfill({
					status: 200,
					contentType: "application/json",
					body: JSON.stringify({
						success: true,
						access_token: mintToken("analyst", ["analyst"]),
						token_type: "bearer"
					})
				})
		)
		await signIn(page)
		await page.goto("/agents/detection-rules?tab=packs")
		await expect(page.locator(".n-tabs-tab--active")).toHaveText("Rule files", { timeout: 60_000 })
		await expect(page.locator(".n-tabs-tab")).toHaveText(["Rule files"])
		await expect(page.getByText("local_rules.xml")).toBeVisible()
		await shot(page, "rule-packs-analyst")
		expect(backend.requests.filter(r => r.includes("/wazuh_rule_packs"))).toEqual([])
	})
})
