import type { BrowserContext, Page, Route } from "@playwright/test"
import type { AgentMatch, AttackSurfaceService } from "../src/types/attack-surface"
import { expect, test } from "@playwright/test"
import {
	agentMatch,
	assetDetail,
	counts,
	customer,
	fixList,
	rated,
	service,
	serviceDetail,
	software,
	untraced,
	vulnerability
} from "../src/components/attackSurface/__tests__/fixtures"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * The vulnerabilities behind the open ports (#1468) in a real browser: the list narrowed to the vulnerable ports, a
 * port opened from it, a vulnerability followed to its finding on the agent and back, and an agent confirmed, whose
 * software then shows. How the software is found, and what Wazuh lists in it, are the backend's tests.
 */

const LONG = "A crafted request can crash a worker process of the example web server. ".repeat(4)

/** The first is the worst, by far the likeliest to be exploited, and on CISA's list already. */
function flaw(index: number) {
	const severity = index === 0 ? "critical" : index === 6 ? "medium" : "high"
	return vulnerability({
		cve: `CVE-2026-100${index}`,
		severity,
		epss: index ? 0.1 / index : 0.94421,
		kev: index ? null : { added: "2026-12-18", ransomware: true },
		description: LONG
	})
}

const NGINX = software({
	vulnerabilities: rated({ critical: 1, high: 5, medium: 1 }),
	epss: 0.94421,
	listed: Array.from({ length: 7 }, (_, index) => flaw(index))
})

const REMOTE_DESKTOP = software({
	id: 8,
	name: "Remote Desktop",
	version: "10.0.20348.2113",
	packages: null,
	method: "service",
	evidence: { process: "svchost.exe", service: "TermService" },
	vulnerabilities: rated({ critical: 1 }),
	epss: 0.38112,
	listed: [
		vulnerability({ cve: "CVE-2026-2001", severity: "critical", package_name: "Microsoft Windows Server 2022" })
	]
})

/** A port with this software on its agent, and what CoPilot says of it as a whole. */
function port(id: number, number: number, match: Partial<AgentMatch>, vulnerable: AttackSurfaceService["vulnerable"]) {
	const agents = [agentMatch(match)]
	const [first] = agents[0].software
	const known = vulnerable === "listed" && first
	return service({
		id,
		port: number,
		agents,
		vulnerable,
		vulnerabilities: known ? first.vulnerabilities : rated(),
		epss: known ? first.epss : null
	})
}

async function installBackend(context: BrowserContext) {
	const asked: URLSearchParams[] = []
	const windows = { method: "connects_from", evidence: { address: "192.0.2.10", seen_by: "wazuh" } } as const
	let services = [
		port(2, 443, { software: [NGINX] }, "listed"),
		port(3, 3389, { ...windows, state: "suggested" }, null),
		port(4, 8443, { software: [untraced("container", { process: "docker-proxy" })] }, "unknown"),
		port(5, 22, { software: [software({ id: 9, name: "OpenSSH" })] }, "none")
	]
	const asset = () => assetDetail({ services, findings: [] })
	const json = (route: Route, body: object) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({ success: true, message: "", ...body })
		})

	await context.route(
		url => url.pathname.startsWith("/api/"),
		async route => {
			const url = new URL(route.request().url())
			const path = url.pathname.replace(/^\/api/, "")
			if (path === "/attack_surface/runner") return json(route, { problem: null, runner: null })
			if (path === "/attack_surface/global")
				return json(route, { scanning_enabled: true, updated_at: null, updated_by_username: null })
			if (path === "/attack_surface/overview") {
				const vulnerable_ports = rated({ critical: services.filter(one => one.vulnerable === "listed").length })
				return json(route, { customers: [customer({ vulnerable_ports })], changes_days: 7 })
			}
			if (path === "/attack_surface/fixes") return json(route, fixList())
			if (path === "/attack_surface/assets") return json(route, { assets: [asset()], total: 1 })
			if (path === "/attack_surface/services") {
				asked.push(url.searchParams)
				const listed = services.filter(
					one => !url.searchParams.get("vulnerable") || one.vulnerable === "listed"
				)
				return json(route, { services: listed, total: listed.length })
			}
			if (path === "/attack_surface/findings")
				return json(route, { findings: [], total: 0, severities: counts(), rules: [] })
			if (path === "/attack_surface/events") return json(route, { events: [], more: false })
			const opened = services.find(one => path === `/attack_surface/ACME/services/${one.id}`)
			if (opened) return json(route, { service: serviceDetail(opened) })
			if (path === "/attack_surface/ACME/assets/1") return json(route, { asset: asset() })
			if (path === "/attack_surface/ACME/assets/1/agents") {
				const said = { method: "manual", evidence: { by: "admin" }, software: [REMOTE_DESKTOP] } as const
				services = services.map(one =>
					one.id === 3 ? port(3, 3389, { ...said, software: [REMOTE_DESKTOP] }, "listed") : one
				)
				return json(route, { asset: { ...asset(), version: 2 }, message: "Agents saved" })
			}
			if (path === "/vulnerabilities/search") {
				const found = {
					cve_id: url.searchParams.get("cve_id"),
					severity: "Critical",
					title: "nginx",
					agent_name: "web-01",
					agent_id: "014",
					customer_code: "ACME",
					package_name: "nginx",
					package_version: "1.24.0-2ubuntu7",
					base_score: 9.8,
					epss_score: "0.94421"
				}
				return json(route, { vulnerabilities: [found], total_count: 1 })
			}
			if (path === "/agents/014") {
				const agent = {
					agent_id: "014",
					hostname: "web-01",
					ip_address: "10.0.0.5",
					os: "Ubuntu 22.04",
					label: "ACME",
					criticality: "High",
					critical_asset: false,
					wazuh_last_seen: "2026-12-20T19:00:00",
					velociraptor_id: null,
					velociraptor_last_seen: "2026-12-20T19:00:00",
					wazuh_agent_version: "4.14.1",
					wazuh_agent_status: "active",
					velociraptor_agent_version: "",
					customer_code: "ACME",
					quarantined: false
				}
				return json(route, { agents: [agent] })
			}
			return route.fallback()
		}
	)
	return asked
}

async function choose(page: Page, testid: string, option: string) {
	await page.getByTestId(testid).click()
	await page.locator(".n-base-select-option").getByText(option, { exact: true }).click()
}

test.describe("the vulnerabilities behind the open ports", () => {
	let asked: URLSearchParams[]

	test.beforeEach(async ({ context, page }) => {
		await installMockBackend(context)
		asked = await installBackend(context)
		await signIn(page)
	})

	test("the vulnerable ports are listed, one is opened, and a vulnerability leads to its finding and back", async ({
		page
	}) => {
		await page.goto("/attack-surface?customer=ACME&tab=services")
		await expect(page.getByTestId("attack-surface-customer-vulnerable")).toContainText("1 critical")
		const worst = page.getByTestId("attack-surface-service-2").getByTestId("attack-surface-vulnerable")
		await expect(worst).toHaveText(/1\s*critical\s*5\s*high\s*\+1\s*EPSS 94\.4%/)
		await expect(page.getByTestId("attack-surface-service-4")).toContainText("Not known")
		await expect(page.getByTestId("attack-surface-service-5")).toContainText("None listed")

		await choose(page, "attack-surface-services-vulnerable", "Critical or high")
		await choose(page, "attack-surface-services-sort", "Likeliest exploited first")
		await expect(page.getByTestId("attack-surface-service-5")).toHaveCount(0)
		await expect.poll(() => asked.at(-1)?.get("sort")).toBe("vulnerability")
		expect(asked.at(-1)?.get("vulnerable")).toBe("high")

		await page.getByTestId("attack-surface-service-2").click()
		const section = page.getByTestId("attack-surface-software")
		await expect(section.getByTestId("attack-surface-software-name")).toHaveText("NGINX 1.24.0-2ubuntu7")
		const listed = section.getByTestId("attack-surface-vulnerability")
		await expect(listed).toHaveCount(5)
		await expect(listed.getByText("Known exploited", { exact: true })).toHaveCount(1)
		await expect(listed.first()).toContainText("Known exploited")
		await expect(section).toContainText("Those known to be exploited first, then the likeliest to be")
		await section.getByTestId("attack-surface-software-more").click()
		await expect(listed).toHaveCount(7)

		await section.getByRole("link", { name: "CVE-2026-1000" }).click()
		await expect(page).toHaveURL(/\/agents\/vulnerability-overview\/web-01\/CVE-2026-1000\?.*agent=014/)
		await expect(page.getByText("Package Information")).toBeVisible()
		await page.goBack()
		await expect(page).toHaveURL(/customer=ACME&tab=services&service=2/)
		await expect(section).toBeVisible()
	})

	test("once someone confirms the agent, its software shows, on its page too", async ({ page }) => {
		await page.goto("/attack-surface?customer=ACME&tab=services&service=3")
		const section = page.getByTestId("attack-surface-software")
		await expect(section).toContainText("Once someone confirms which agent answers")
		await page.getByTestId("attack-surface-agent-confirm").click()
		await expect(section.getByTestId("attack-surface-software-name")).toHaveText(
			"Remote Desktop (Windows 10.0.20348.2113)"
		)
		await expect(section.getByTestId("attack-surface-software-windows")).toContainText("names Remote Desktop")
		await expect(section.getByTestId("attack-surface-vulnerability")).toContainText("CVE-2026-2001")
		// The list and the customer's figures behind it are read again.
		await expect(page.getByTestId("attack-surface-customer-vulnerable")).toContainText("2 critical")

		await page.getByTestId("attack-surface-agents").getByRole("link", { name: "web-01" }).click()
		const card = page.getByTestId("agent-exposure-card")
		await expect(card.getByTestId("agent-exposure-vulnerable-3")).toHaveText(
			/Vulnerabilities\s*Remote Desktop\s*1\s*critical/
		)
		await expect(card.getByTestId("agent-exposure-vulnerable-4")).toContainText("Not known: in a container")
	})

	test("at a phone's width nothing scrolls sideways", async ({ page }) => {
		await page.setViewportSize({ width: 360, height: 800 })
		for (const [path, shown] of [
			["/attack-surface", "attack-surface-vulnerable-ACME"],
			["/attack-surface?customer=ACME&tab=services", "attack-surface-vulnerable"],
			["/attack-surface?customer=ACME&tab=services&service=2", "attack-surface-vulnerability"],
			["/attack-surface?customer=ACME&asset=1", "attack-surface-asset-services"],
			["/agents/014", "agent-exposure-vulnerable-2"]
		]) {
			await page.goto(path)
			await expect(page.getByTestId(shown).first()).toBeVisible()
			const overflow = await page.evaluate(() => {
				const wide = [document.documentElement, ...document.querySelectorAll(".n-drawer-body-content-wrapper")]
				return Math.max(...wide.map(element => element.scrollWidth - element.clientWidth))
			})
			expect(overflow, path).toBeLessThanOrEqual(0)
		}
	})
})
