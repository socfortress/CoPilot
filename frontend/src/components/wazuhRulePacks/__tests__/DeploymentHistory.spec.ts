/**
 * The deployments list (#1447, PR D): each deploy and rollback with what it did, one opened from the URL and followed
 * while it runs, and a rollback that asks first, names what it puts back, and opens the rollback it started.
 */
import type { Deployment, DeploymentSummary } from "@/types/wazuh-rule-packs"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import DeploymentHistory from "../DeploymentHistory.vue"

const api = vi.hoisted(() => ({ deployments: vi.fn(), deployment: vi.fn(), rollback: vi.fn() }))
const message = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() }))
const router = vi.hoisted(() => ({ query: {} as Record<string, string>, push: vi.fn(), replace: vi.fn() }))

vi.mock("@/api", () => ({ default: { wazuhRulePacks: api } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))
vi.mock("vue-router", () => ({
	useRoute: () => ({ query: router.query }),
	useRouter: () => ({ push: router.push, replace: router.replace })
}))

enableAutoUnmount(afterEach)

const DEPLOY_ID = "20261214T200100Z-0a1b2c3d"
const ROLLBACK_ID = "20261214T210000Z-9f8e7d6c"

function summary(extra: Partial<DeploymentSummary> = {}): DeploymentSummary {
	return {
		id: DEPLOY_ID,
		kind: "deploy",
		rollback_of: null,
		state: "succeeded",
		message: "Deployed: 1 written, 0 deleted; analysisd restarted on manager.",
		requested_by: "admin",
		started_at: "2026-12-14T20:01:00Z",
		finished_at: "2026-12-14T20:03:00Z",
		release_sequence: 742,
		packs: ["auth"],
		writes: 1,
		deletes: 0,
		rolled_back_by: null,
		can_roll_back: true,
		...extra
	}
}

function deployment(state: Deployment["state"], extra: Partial<Deployment> = {}): Deployment {
	return {
		id: DEPLOY_ID,
		kind: "deploy",
		rollback_of: null,
		state,
		message: state === "running" ? "Under way." : "Deployed: 1 written, 0 deleted; analysisd restarted on manager.",
		requested_by: "admin",
		requested_by_id: 1,
		started_at: "2026-12-14T20:01:00Z",
		finished_at: state === "running" ? null : "2026-12-14T20:03:00Z",
		heartbeat_at: "2026-12-14T20:02:00Z",
		release_sequence: 742,
		release_commit: "f".repeat(40),
		bundle_sha256: "a".repeat(64),
		packs: ["auth"],
		files: [
			{
				dir: "etc/rules",
				name: "100100-auth.xml",
				action: "write",
				before_sha256: "b".repeat(64),
				after_sha256: "c".repeat(64),
				pack: "auth"
			}
		],
		steps: [
			{
				name: "review",
				status: "done",
				detail: "the manager still matches the review",
				at: "2026-12-14T20:01:00Z"
			}
		],
		nodes: ["manager"],
		clustered: false,
		load_messages: [],
		log_warnings: [],
		rollback: null,
		rolled_back_by: null,
		can_roll_back: state !== "running",
		...extra
	}
}

const $ = (testId: string) => document.querySelector<HTMLElement>(`[data-testid="${testId}"]`)
const text = (testId: string) => $(testId)?.textContent?.replace(/\s+/g, " ").trim() ?? ""

async function click(element: HTMLElement | null) {
	if (!element) throw new Error("nothing to click")
	element.click()
	await flushPromises()
}

function render() {
	return mount(DeploymentHistory, { attachTo: document.body })
}

beforeEach(() => {
	setActivePinia(createPinia())
	vi.clearAllMocks()
	router.query = {}
	api.deployments.mockResolvedValue({ data: [] })
})

afterEach(() => {
	vi.useRealTimers()
	document.body.innerHTML = ""
})

describe("the deployments", () => {
	it("lists each deploy and rollback with what it did, and opens one in the URL", async () => {
		api.deployments.mockResolvedValue({
			data: [
				summary({
					id: ROLLBACK_ID,
					kind: "rollback",
					rollback_of: DEPLOY_ID,
					release_sequence: null,
					packs: [],
					started_at: "2026-12-14T21:00:00Z"
				}),
				summary({ rolled_back_by: ROLLBACK_ID, can_roll_back: false })
			]
		})
		render()
		await flushPromises()
		expect(text(`deployment-${ROLLBACK_ID}`)).toContain(`Rollback of ${DEPLOY_ID} · 1 file written · by admin`)
		expect(text(`deployment-${DEPLOY_ID}`)).toContain(
			"Deploy of auth · release 742 · 1 file written · by admin · rolled back since"
		)
		expect(text(`deployment-${DEPLOY_ID}`)).toContain("Succeeded")

		await click($(`deployment-${DEPLOY_ID}`))
		expect(router.push).toHaveBeenCalledWith({ query: { deployment: DEPLOY_ID } })
		expect(api.rollback).not.toHaveBeenCalled()
	})

	it("says there is none yet, or why it can't read them", async () => {
		render()
		await flushPromises()
		expect(text("deployment-history")).toContain("No deploy yet")

		api.deployments.mockRejectedValue({ response: { status: 502, data: { message: "MinIO couldn't be read." } } })
		const wrapper = render()
		await flushPromises()
		expect(wrapper.text()).toContain("MinIO couldn't be read.")
	})

	it("follows an opened deployment while it runs, then reads the list again", async () => {
		vi.useFakeTimers()
		router.query = { deployment: DEPLOY_ID }
		api.deployment
			.mockResolvedValueOnce({ data: deployment("running") })
			.mockResolvedValueOnce({ data: deployment("succeeded") })
		const wrapper = render()
		await flushPromises()
		expect(api.deployment).toHaveBeenCalledWith(DEPLOY_ID, expect.anything())
		expect(text("deployment-state")).toBe("Running")
		expect($("deployment-rollback-open")).toBeNull()

		await vi.advanceTimersByTimeAsync(2000)
		await flushPromises()
		expect(text("deployment-state")).toBe("Succeeded")
		expect(wrapper.emitted("changed")).toHaveLength(1)
		expect(api.deployments).toHaveBeenCalledTimes(2)

		await vi.advanceTimersByTimeAsync(10000)
		expect(api.deployment).toHaveBeenCalledTimes(2)
	})

	it("asks before a rollback, names what it puts back, and opens the rollback it started", async () => {
		router.query = { deployment: DEPLOY_ID, tab: "packs" }
		api.deployment.mockResolvedValue({ data: deployment("succeeded") })
		api.rollback.mockResolvedValue({ data: { deployment_id: ROLLBACK_ID, message: "Rolling back 1 file" } })
		render()
		await flushPromises()
		await click($("deployment-rollback-open"))
		expect(text("deployment-rollback-confirm")).toContain(
			`This puts its file back as they were before ${DEPLOY_ID} and restarts the manager.`
		)
		expect(api.rollback).not.toHaveBeenCalled()

		await click($("deployment-rollback"))
		expect(api.rollback).toHaveBeenCalledWith(DEPLOY_ID)
		expect(message.info).toHaveBeenCalledWith("Rolling back 1 file", expect.anything())
		expect(router.replace).toHaveBeenCalledWith({ query: { deployment: ROLLBACK_ID, tab: "packs" } })
		expect(api.deployments).toHaveBeenCalledTimes(2)
	})

	it("says why a rollback was refused, and changes nothing", async () => {
		router.query = { deployment: DEPLOY_ID }
		api.deployment.mockResolvedValue({ data: deployment("succeeded") })
		api.rollback.mockRejectedValue({
			response: {
				status: 409,
				data: { message: "etc/rules/100100-auth.xml changed on the manager since the deployment." }
			}
		})
		render()
		await flushPromises()
		await click($("deployment-rollback-open"))
		await click($("deployment-rollback"))
		expect(message.error).toHaveBeenCalledWith(
			"etc/rules/100100-auth.xml changed on the manager since the deployment.",
			expect.anything()
		)
		expect(router.replace).not.toHaveBeenCalled()
	})

	it("closes the opened deployment with replace, so Back doesn't reopen it", async () => {
		router.query = { deployment: DEPLOY_ID, tab: "packs" }
		api.deployment.mockResolvedValue({ data: deployment("succeeded") })
		render()
		await flushPromises()
		const close = [...document.querySelectorAll<HTMLButtonElement>("button")].find(
			b => b.textContent?.trim() === "Close"
		)
		await click(close ?? null)
		expect(router.replace).toHaveBeenCalledWith({ query: { tab: "packs" } })
		expect(router.push).not.toHaveBeenCalled()
	})
})
