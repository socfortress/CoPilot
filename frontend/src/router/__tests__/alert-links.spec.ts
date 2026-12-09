/**
 * An alert's link in a notification opens the alert's page.
 *
 * The alert triggers' emails linked `/alerts/<id>`, which no route matched, so their
 * recipients landed on Not Found. The backend now links `/incident-management/alerts/<id>`
 * (`IncidentManagement-Alert`); links already sent redirect there.
 */

import type { RouteRecordRaw } from "vue-router"
import { describe, expect, it } from "vitest"
import { createMemoryHistory, createRouter } from "vue-router"
import { routes } from "../routes"

const Stub = { template: "<div />" }

/** The app's routes with every component stubbed, so a navigation loads no page. */
function stubbed(records: RouteRecordRaw[]): RouteRecordRaw[] {
	return records.map(record => {
		const copy = { ...record } as RouteRecordRaw & { component?: unknown; children?: RouteRecordRaw[] }
		if (copy.component) copy.component = Stub
		if (copy.children) copy.children = stubbed(copy.children)
		return copy as RouteRecordRaw
	})
}

async function open(path: string) {
	const router = createRouter({ history: createMemoryHistory(), routes: stubbed(routes) })
	await router.push(path)
	return router.currentRoute.value
}

describe("alert links", () => {
	it("the path the notifications link opens the alert's page", async () => {
		const route = await open("/incident-management/alerts/42")
		expect(route.name).toBe("IncidentManagement-Alert")
		expect(route.params.id).toBe("42")
	})

	it("an old /alerts/<id> link redirects to the alert's page", async () => {
		const route = await open("/alerts/42")
		expect(route.name).toBe("IncidentManagement-Alert")
		expect(route.params.id).toBe("42")
		expect(route.fullPath).toBe("/incident-management/alerts/42")
	})

	it("the other alert pages keep their paths", async () => {
		expect((await open("/alerts")).name).toBe("Alerts-SIEM")
		expect((await open("/alerts/siem")).name).toBe("Alerts-SIEM")
		expect((await open("/alerts/siem/wazuh-acme_1")).name).toBe("Alerts-SIEM-Summary")
	})

	it("a non-numeric id is still not found", async () => {
		expect((await open("/alerts/not-an-id")).name).toBe("NotFound")
	})
})
