import type { BrowserContext, Route } from "@playwright/test"
import type { AgentsUpdate, AttackSurfaceAssetDetail } from "../src/types/attack-surface"
import { expect, test } from "@playwright/test"
import {
	agentDecision,
	agentMatch,
	assetDetail,
	counts,
	customer,
	exposedAgent,
	finding,
	fixList,
	service,
	serviceDetail
} from "../src/components/attackSurface/__tests__/fixtures"
import { installMockBackend, signIn } from "./mock-backend"

/**
 * The agents behind the open ports (#1468) in a real browser: a suggestion confirmed from the port's drawer, an agent
 * chosen by hand for every port of an address from the customer's own, the list telling who answers, and the agent's
 * page saying where the internet reaches it. The backend here keeps what is said, as CoPilot does; who may say it, and
 * how agents are found, are the backend's tests.
 */

const WEB_01 = exposedAgent()
const FILE_01 = exposedAgent({ agent_id: "020", hostname: "file-01", os: "Windows Server 2022", criticality: null })

function agentRow(agent: typeof WEB_01) {
	return {
		agent_id: agent.agent_id,
		hostname: agent.hostname,
		ip_address: "10.0.0.5",
		os: agent.os,
		label: "ACME",
		criticality: agent.criticality,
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
}

async function installBackend(context: BrowserContext) {
	const said: AgentsUpdate[] = []
	const rdp = service({
		id: 3,
		port: 3389,
		name: "ms-wbt-server",
		product: null,
		version: null,
		tunnel: null,
		tls: null,
		tls_not_after: null,
		tls_cert_sha256: null,
		http: null
	})
	let stored: AttackSurfaceAssetDetail = assetDetail({
		services: [
			service({
				id: 2,
				agents: [
					agentMatch({
						state: "suggested",
						method: "connects_from",
						evidence: { address: "192.0.2.10", seen_by: "velociraptor", listening: true, process: "nginx" }
					})
				]
			}),
			rdp
		],
		findings: [finding()]
	})
	const json = (route: Route, body: unknown) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({ success: true, message: "", ...(body as object) })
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
				return json(route, {
					customers: [customer({ open_ports: 2, ports_matched: 0, ports_suggested: 1, exposed_agents: 0 })],
					changes_days: 7
				})
			}
			if (path === "/attack_surface/fixes") return json(route, fixList())
			if (path === "/attack_surface/assets") return json(route, { assets: [stored], total: 1 })
			if (path === "/attack_surface/services") {
				const hostname = url.searchParams.get("hostname")
				const services = stored.services.filter(
					one => !hostname || one.agents.some(match => match.agent.hostname === hostname)
				)
				return json(route, { services, total: services.length })
			}
			if (path === "/attack_surface/findings")
				return json(route, { findings: [], total: 0, severities: counts(), rules: [] })
			if (path === "/attack_surface/events") return json(route, { events: [], more: false })
			const port = stored.services.find(one => path === `/attack_surface/ACME/services/${one.id}`)
			if (port) return json(route, { service: serviceDetail(port) })
			if (path === "/attack_surface/ACME/assets/1") return json(route, { asset: stored })
			if (path === "/attack_surface/ACME/assets/1/agents") {
				const body = route.request().postDataJSON() as AgentsUpdate
				said.push(body)
				const of = (one: { port: number | null }) => one.port === body.port
				const known = [WEB_01, FILE_01]
				const decisions = [
					...stored.agent_decisions.filter(one => !of(one)),
					...body.agents.map(one =>
						agentDecision({
							agent: known.find(agent => agent.hostname === one.hostname),
							transport: body.transport,
							port: body.port,
							is_match: one.is_match,
							decided_by_username: "admin"
						})
					)
				]
				const services = stored.services.map(one => {
					const own = decisions.filter(decision => decision.port === one.port && decision.is_match)
					const named = own.length
						? own
						: decisions.filter(decision => decision.port === null && decision.is_match)
					const agents = named.map(decision =>
						agentMatch({
							agent: decision.agent,
							method: "manual",
							evidence: {
								by: "admin",
								at: decision.decided_at,
								...(decision.port === null ? { every_port: true } : {})
							}
						})
					)
					return { ...one, agents }
				})
				stored = { ...stored, version: stored.version + 1, agent_decisions: decisions, services }
				return json(route, { asset: stored, message: "Agents saved" })
			}
			if (path === "/agents") return json(route, { agents: [WEB_01, FILE_01].map(agentRow) })
			if (path === "/agents/014") return json(route, { agents: [agentRow(WEB_01)] })
			return route.fallback()
		}
	)
	return said
}

test.describe("the agents behind the open ports", () => {
	let said: AgentsUpdate[]

	test.beforeEach(async ({ context, page }) => {
		await installMockBackend(context)
		said = await installBackend(context)
		await signIn(page)
	})

	test("a suggestion is confirmed from the port's drawer, and the agent's page then says the internet reaches it", async ({
		page
	}) => {
		await page.goto("/attack-surface?customer=ACME&tab=services")
		await expect(page.getByTestId("attack-surface-customer-ports")).toContainText("1 suggested")
		const row = page.getByTestId("attack-surface-service-2")
		await expect(row.getByTestId("attack-surface-agent-names")).toHaveText(/web-01\s*suggested/)

		await row.click()
		const agents = page.getByTestId("attack-surface-agents")
		await expect(agents.getByTestId("attack-surface-agent-reason")).toHaveText(
			"It reaches Velociraptor from 192.0.2.10, and it is the only one there that listens on the port (nginx)."
		)
		await expect(agents).toContainText("CoPilot isn't sure of this one.")
		await agents.getByTestId("attack-surface-agent-confirm").click()
		await expect(agents.getByTestId("attack-surface-agent-reason")).toContainText("admin said so")
		expect(said).toEqual([
			{
				expected_version: 1,
				transport: "tcp",
				port: 443,
				agents: [{ agent_id: "014", hostname: "web-01", is_match: true }]
			}
		])
		// The list behind it reads itself again.
		await expect(row.getByTestId("attack-surface-agent-names")).toHaveText("web-01")

		await agents.getByRole("link", { name: "web-01" }).click()
		await expect(page).toHaveURL(/\/agents\/014$/)
		const exposure = page.getByTestId("agent-exposure-card")
		await expect(exposure.getByTestId("agent-exposure-summary")).toHaveText(
			"External scans found this agent behind these open ports."
		)
		await exposure.getByTestId("agent-exposure-service-2").click()
		await expect(page).toHaveURL(/customer=ACME&tab=services&service=2/)
		await expect(page.getByTestId("attack-surface-agent")).toContainText("web-01")
	})

	test("an agent is chosen by hand for every port of an address, and taken back", async ({ page }) => {
		await page.goto("/attack-surface?customer=ACME&asset=1")
		const ports = page.getByTestId("attack-surface-asset-services")
		await ports.getByTestId("attack-surface-agent-choose").click()
		const dialog = page.getByTestId("attack-surface-agent-chooser")
		await expect(dialog).toContainText("Which of the customer's agents answers on every port of 192.0.2.10?")
		await expect(dialog.getByTestId("attack-surface-agent-save")).toBeDisabled()

		await dialog.getByTestId("attack-surface-agent-select").click()
		await page.keyboard.type("file")
		await page.getByText("file-01").last().click()
		// The menu stays open for another one: a click beside it closes it.
		await dialog.getByText("Which of the customer's agents").click()
		await dialog.getByTestId("attack-surface-agent-save").click()
		await expect(dialog).toHaveCount(0)
		expect(said).toEqual([
			{
				expected_version: 1,
				transport: null,
				port: null,
				agents: [{ agent_id: "020", hostname: "file-01", is_match: true }]
			}
		])
		await expect(ports.getByTestId("attack-surface-asset-service-3")).toContainText("file-01")
		await expect(ports.getByTestId("attack-surface-agent-decision")).toContainText("file-01 answers on every port")

		await ports.getByTestId("attack-surface-agent-take-back").click()
		await expect(ports.getByTestId("attack-surface-agent-decision")).toHaveCount(0)
		expect(said[1]).toEqual({ expected_version: 2, transport: null, port: null, agents: [] })
	})

	test("at a phone's width the lists, the drawer and the agent's page don't scroll sideways", async ({ page }) => {
		await page.setViewportSize({ width: 360, height: 800 })
		for (const [path, shown] of [
			["/attack-surface?customer=ACME&tab=services", "attack-surface-service-2"],
			["/attack-surface?customer=ACME&tab=services&service=2", "attack-surface-agent"],
			["/attack-surface?customer=ACME&asset=1", "attack-surface-asset-services"],
			["/agents/014", "agent-exposure-card"]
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
