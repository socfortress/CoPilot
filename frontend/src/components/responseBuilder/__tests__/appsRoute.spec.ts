/**
 * The builder's view in the URL (D05): `?view=apps&app=&action=` read back exactly, other keys (the alert)
 * kept, entering the Apps page pushed once so browser Back returns to the Editor, everything else replaced,
 * and nothing ever added to a playbook from the query.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h } from "vue"
import { createMemoryHistory, createRouter } from "vue-router"
import { readAppsQuery, useAppsRoute, withAppsQuery } from "../appsRoute"

describe("readAppsQuery and withAppsQuery", () => {
	it("reads a string, or an array's first string, of 1 to 300 characters; any view but apps is the editor", () => {
		expect(readAppsQuery({ view: "apps", app: "velociraptor", action: "Windows.System.Pslist" })).toEqual({
			view: "apps",
			app: "velociraptor",
			action: "Windows.System.Pslist"
		})
		expect(readAppsQuery({ view: ["apps", "editor"], app: [null, "wazuh"] })).toEqual({ view: "apps", app: "wazuh", action: null })
		expect(readAppsQuery({ view: "editor", app: "", action: "x".repeat(301) })).toEqual({ view: "editor", app: null, action: null })
		expect(readAppsQuery({ view: "Apps" }).view).toBe("editor")
		expect(readAppsQuery({}).view).toBe("editor")
	})

	it("keeps the alert, removes a null key and leaves the editor's view out", () => {
		expect(withAppsQuery({ alert: "12", view: "apps", app: "v", action: "a" }, { view: "editor" })).toEqual({ alert: "12", app: "v", action: "a" })
		expect(withAppsQuery({ alert: "12" }, { view: "apps", app: "v", action: null })).toEqual({ alert: "12", view: "apps", app: "v" })
	})

	it("never reads an add from the query", () => {
		const state = readAppsQuery({ view: "apps", add: "copilot-actions:X", app: "copilot_actions" })
		expect(Object.keys(state).sort()).toEqual(["action", "app", "view"])
	})
})

/** Memory history's back and forward settle a tick later than a push. */
async function settle() {
	await flushPromises()
	await new Promise(r => setTimeout(r, 20))
	await flushPromises()
}

describe("useAppsRoute", () => {
	async function setup(path = "/response-builder?alert=7") {
		const router = createRouter({
			history: createMemoryHistory(),
			routes: [
				{ path: "/", component: { render: () => null } },
				{ path: "/response-builder", component: { render: () => null } }
			]
		})
		// a page before the builder, so a Back that leaves the builder has somewhere to go
		await router.push("/")
		await router.push(path)
		await router.isReady()
		let handle: ReturnType<typeof useAppsRoute> | null = null
		const Host = defineComponent({
			setup() {
				handle = useAppsRoute()
				return () => h("div")
			}
		})
		mount(Host, { global: { plugins: [router] } })
		if (!handle) throw new Error("no handle")
		return { router, apps: handle as ReturnType<typeof useAppsRoute> }
	}

	it("pushes once to enter the Apps page and replaces everything else; a navigation that changes nothing is skipped", async () => {
		const { router, apps } = await setup()
		const push = vi.spyOn(router, "push")
		const replace = vi.spyOn(router, "replace")
		apps.enterApps()
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({ alert: "7", view: "apps" })
		expect(push).toHaveBeenCalledTimes(1)
		apps.enterApps()
		await flushPromises()
		expect(push).toHaveBeenCalledTimes(1)
		expect(replace).not.toHaveBeenCalled()
		apps.setApp("velociraptor")
		await flushPromises()
		apps.setAction("Windows.System.Pslist")
		await flushPromises()
		expect(apps.state.value).toEqual({ view: "apps", app: "velociraptor", action: "Windows.System.Pslist" })
		// a new app clears the action
		apps.setApp("wazuh")
		await flushPromises()
		expect(apps.state.value).toEqual({ view: "apps", app: "wazuh", action: null })
		apps.setApp("velociraptor")
		await flushPromises()
		apps.setAction("Windows.System.Pslist")
		await flushPromises()
		// back to the editor goes back over the pushed entry (no second Editor entry), and Apps reopens on the same doc
		const back = vi.spyOn(router, "back")
		apps.showEditor()
		await settle()
		expect(back).toHaveBeenCalledTimes(1)
		expect(router.currentRoute.value.query).toEqual({ alert: "7" })
		expect(apps.state.value.view).toBe("editor")
		apps.showEditor()
		await settle()
		expect(back).toHaveBeenCalledTimes(1)
		expect(push).toHaveBeenCalledTimes(1)
		expect(replace).toHaveBeenCalledTimes(5)
		apps.enterApps()
		await settle()
		expect(push).toHaveBeenCalledTimes(2)
		expect(apps.state.value).toEqual({ view: "apps", app: "velociraptor", action: "Windows.System.Pslist" })
	})

	it("editor, Apps, then the Editor button: the next browser Back leaves the builder, never a second Editor", async () => {
		const { router, apps } = await setup()
		apps.enterApps()
		await settle()
		apps.setApp("velociraptor")
		await settle()
		apps.showEditor()
		await settle()
		expect(apps.state.value.view).toBe("editor")
		expect(router.currentRoute.value.fullPath).toBe("/response-builder?alert=7")
		router.back()
		await settle()
		expect(router.currentRoute.value.path).toBe("/")
		// and Forward, Forward comes back to the Apps page on the same app
		router.forward()
		await settle()
		router.forward()
		await settle()
		expect(apps.state.value).toEqual({ view: "apps", app: "velociraptor", action: null })
	})

	it("from a deep link, the Editor button replaces (Back would leave the builder) and keeps the app and action", async () => {
		const { router, apps } = await setup("/response-builder?view=apps&app=velociraptor&action=Windows.System.Pslist")
		const back = vi.spyOn(router, "back")
		apps.showEditor()
		await settle()
		expect(back).not.toHaveBeenCalled()
		expect(router.currentRoute.value.query).toEqual({ app: "velociraptor", action: "Windows.System.Pslist" })
		apps.enterApps()
		await settle()
		expect(apps.state.value).toEqual({ view: "apps", app: "velociraptor", action: "Windows.System.Pslist" })
	})

	it("browser Back from the Apps page returns to the Editor, and Forward to the same doc", async () => {
		const { router, apps } = await setup()
		apps.enterApps()
		await flushPromises()
		apps.setApp("velociraptor")
		await flushPromises()
		apps.setAction("Windows.System.Pslist")
		await flushPromises()
		router.back()
		await flushPromises()
		await new Promise(r => setTimeout(r, 20))
		expect(apps.state.value.view).toBe("editor")
		expect(router.currentRoute.value.path).toBe("/response-builder")
		expect(router.currentRoute.value.query).toEqual({ alert: "7" })
		router.forward()
		await flushPromises()
		await new Promise(r => setTimeout(r, 20))
		expect(apps.state.value).toEqual({ view: "apps", app: "velociraptor", action: "Windows.System.Pslist" })
	})

	it("opens straight on a deep link", async () => {
		const { apps } = await setup("/response-builder?view=apps&app=velociraptor&action=Windows.System.Pslist")
		expect(apps.state.value).toEqual({ view: "apps", app: "velociraptor", action: "Windows.System.Pslist" })
	})
})

describe("the approvals view (D38)", () => {
	async function setup(path = "/response-builder?alert=7") {
		const router = createRouter({
			history: createMemoryHistory(),
			routes: [
				{ path: "/", component: { render: () => null } },
				{ path: "/response-builder", component: { render: () => null } }
			]
		})
		await router.push("/")
		await router.push(path)
		await router.isReady()
		let handle: ReturnType<typeof useAppsRoute> | null = null
		const Host = defineComponent({
			setup() {
				handle = useAppsRoute()
				return () => h("div")
			}
		})
		mount(Host, { global: { plugins: [router] } })
		if (!handle) throw new Error("no handle")
		return { router, apps: handle as ReturnType<typeof useAppsRoute> }
	}

	it("reads ?view=approvals; any other value is the editor", () => {
		expect(readAppsQuery({ view: "approvals" }).view).toBe("approvals")
		expect(readAppsQuery({ view: "Approvals" }).view).toBe("editor")
		expect(withAppsQuery({ alert: "3" }, { view: "approvals" })).toEqual({ alert: "3", view: "approvals" })
	})

	it("enters the queue with a replace (no push), and the Editor from it replaces too", async () => {
		const { router, apps } = await setup()
		const push = vi.spyOn(router, "push")
		const replace = vi.spyOn(router, "replace")
		const back = vi.spyOn(router, "back")
		apps.enterApprovals()
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({ alert: "7", view: "approvals" })
		expect(apps.state.value.view).toBe("approvals")
		expect(push).not.toHaveBeenCalled()
		expect(replace).toHaveBeenCalledTimes(1)
		apps.enterApprovals()
		await flushPromises()
		expect(replace).toHaveBeenCalledTimes(1)
		apps.showEditor()
		await flushPromises()
		expect(router.currentRoute.value.query).toEqual({ alert: "7" })
		expect(back).not.toHaveBeenCalled()
		expect(replace).toHaveBeenCalledTimes(2)
	})

	it("apps pushed, then the queue, then the Editor goes Back over the pushed entry", async () => {
		const { router, apps } = await setup()
		const push = vi.spyOn(router, "push")
		const back = vi.spyOn(router, "back")
		apps.enterApps()
		await flushPromises()
		apps.enterApprovals()
		await flushPromises()
		expect(push).toHaveBeenCalledTimes(1)
		expect(apps.state.value.view).toBe("approvals")
		apps.showEditor()
		await settle()
		expect(back).toHaveBeenCalledTimes(1)
		expect(apps.state.value.view).toBe("editor")
		expect(router.currentRoute.value.query).toEqual({ alert: "7" })
	})

	it("apps from the queue replaces (the queue is no Editor to come back to)", async () => {
		const { router, apps } = await setup("/response-builder?alert=7&view=approvals")
		const push = vi.spyOn(router, "push")
		const replace = vi.spyOn(router, "replace")
		apps.enterApps()
		await flushPromises()
		expect(apps.state.value.view).toBe("apps")
		expect(push).not.toHaveBeenCalled()
		expect(replace).toHaveBeenCalledTimes(1)
	})
})
