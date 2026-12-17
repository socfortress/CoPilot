/**
 * The deploy wizard (#1447, PR D): it reviews before it writes, deploys exactly what was reviewed, follows the run to
 * its result, and sends a stale review back to the review step with the manager as it is now.
 */
import type { Deployment, DeployPreview, PackStatus } from "@/types/wazuh-rule-packs"
import { enableAutoUnmount, flushPromises, mount } from "@vue/test-utils"
import { createPinia, setActivePinia } from "pinia"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import DeployWizard from "../DeployWizard.vue"

const api = vi.hoisted(() => ({ preview: vi.fn(), deploy: vi.fn(), deployment: vi.fn() }))
const message = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() }))

vi.mock("@/api", () => ({ default: { wazuhRulePacks: api } }))
vi.mock("naive-ui", async original => ({
	...(await original<typeof import("naive-ui")>()),
	useMessage: () => message
}))

enableAutoUnmount(afterEach)

function pack(id: string, state: PackStatus["state"], extra: Partial<PackStatus> = {}): PackStatus {
	return {
		id,
		title: `Pack ${id}`,
		summary: `What ${id} detects`,
		folder: id,
		ranges: [],
		state,
		changed_in: 742,
		changed_since_previous: false,
		ignored: false,
		rule_count: 2,
		files: [],
		prerequisites: [],
		review_by: [],
		readme: null,
		warnings: [],
		...extra
	}
}

const PACKS = [
	pack("auth", "update_available"),
	pack("net", "not_installed"),
	pack("old", "update_available", { ignored: true }),
	pack("base", "up_to_date")
]

function preview(extra: Partial<DeployPreview> = {}): DeployPreview {
	return {
		release_sequence: 742,
		bundle_sha256: "a".repeat(64),
		selection: { packs: ["auth"], files: [] },
		packs: [{ id: "auth", title: "Pack auth", state: "update_available", prerequisites: [] }],
		files: [
			{
				name: "100100-auth.xml",
				dir: "etc/rules",
				pack: "auth",
				state: "outdated",
				reason: null,
				disabled_rules: [],
				action: "update",
				skip_reason: null,
				installed_as: null,
				old_names: [],
				before_sha256: "b".repeat(64),
				after_sha256: "c".repeat(64),
				rule_count: 2,
				diff: "--- manager\n+++ release\n@@ -1 +1 @@\n-old\n+new",
				diff_truncated: false
			}
		],
		writes: 1,
		deletes: 0,
		conflicts: [],
		parents: [],
		silences: [],
		high_level: [],
		level_counts: { "5": 2 },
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
		blockers: [],
		warnings: [],
		can_deploy: true,
		review_token: "d".repeat(64),
		read_at: "2026-12-14T20:00:00Z",
		...extra
	}
}

function deployment(state: Deployment["state"], extra: Partial<Deployment> = {}): Deployment {
	return {
		id: "20261214T200100Z-0a1b2c3d",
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
		files: [],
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
function ticked() {
	return [...document.querySelectorAll<HTMLElement>("[data-testid^='deploy-choose-']")]
		.filter(row => row.querySelector(".n-checkbox--checked"))
		.map(row => row.dataset.testid)
}
const text = (testId: string) => $(testId)?.textContent?.replace(/\s+/g, " ").trim() ?? ""

function buttonNamed(label: string): HTMLButtonElement {
	const button = [...document.querySelectorAll<HTMLButtonElement>("button")].find(
		b => b.textContent?.trim() === label
	)
	if (!button) throw new Error(`no button "${label}"`)
	return button
}

async function click(element: HTMLElement | null) {
	if (!element) throw new Error("nothing to click")
	element.click()
	await flushPromises()
}

function render(props: Record<string, unknown> = {}) {
	return mount(DeployWizard, { props: { show: true, packs: PACKS, ...props }, attachTo: document.body })
}

beforeEach(() => {
	setActivePinia(createPinia())
	vi.clearAllMocks()
	api.preview.mockResolvedValue({ data: preview() })
})

afterEach(() => {
	vi.useRealTimers()
	document.body.innerHTML = ""
})

describe("the deploy wizard", () => {
	it("starts with the updates nobody dismissed, and reviews them before anything is written", async () => {
		render()
		await flushPromises()
		expect(ticked()).toEqual(["deploy-choose-auth"])
		expect(text("deploy-step")).toBe("Step 1 of 5: Choose")

		await click($("deploy-to-review"))
		expect(api.preview).toHaveBeenCalledWith({ packs: ["auth"], files: [] }, expect.anything())
		expect(api.deploy).not.toHaveBeenCalled()
		expect(text("deploy-review-summary")).toBe("1 pack from release 742: 1 file written.")
		expect(text("deploy-file-100100-auth.xml")).toContain("Update")

		await click(buttonNamed("Diff"))
		expect(text("deploy-diff-100100-auth.xml")).toContain("+new")
		expect(text("deploy-step")).toBe("Step 2 of 5: Review")
	})

	it("ticks a pack from anywhere on its row, and its checkbox once, named by the pack", async () => {
		render()
		await flushPromises()
		const row = $("deploy-choose-net")
		await click(row?.querySelector<HTMLElement>(".line-clamp-1") ?? null)
		expect(ticked()).toEqual(["deploy-choose-auth", "deploy-choose-net"])
		await click(row?.querySelector<HTMLElement>(".n-checkbox") ?? null)
		expect(ticked()).toEqual(["deploy-choose-auth"])

		const box = row?.querySelector(".n-checkbox")
		const name = document.getElementById(box?.getAttribute("aria-labelledby") ?? "")
		expect(name?.textContent?.replace(/\s+/g, " ").trim()).toBe("Pack net net")
	})

	it("says when a file's diff didn't fit in the review, rather than offering none", async () => {
		const files = preview().files.map(file => ({ ...file, diff: "", diff_truncated: true }))
		api.preview.mockResolvedValue({ data: preview({ files }) })
		render()
		await flushPromises()
		await click($("deploy-to-review"))
		expect(text("deploy-file-100100-auth.xml")).toContain("This review has no room left for its diff")
		expect([...document.querySelectorAll("button")].some(b => b.textContent?.trim() === "Diff")).toBe(false)
	})

	it("opens on the pack it was given", async () => {
		render({ initialPacks: ["net"] })
		await flushPromises()
		await click($("deploy-to-review"))
		expect(api.preview).toHaveBeenCalledWith({ packs: ["net"], files: [] }, expect.anything())
	})

	it("can't continue past a blocked review, and says why", async () => {
		api.preview.mockResolvedValue({
			data: preview({
				can_deploy: false,
				blockers: ["1 deployed rule ID is also defined in a file staying on the manager."]
			})
		})
		render()
		await flushPromises()
		await click($("deploy-to-review"))
		expect(text("deploy-review-blockers")).toContain("1 deployed rule ID is also defined")
		expect($("deploy-continue")?.hasAttribute("disabled")).toBe(true)
	})

	it("adds the packs a missing parent needs, and reviews again", async () => {
		api.preview.mockResolvedValueOnce({
			data: preview({
				can_deploy: false,
				blockers: ["1 deployed rule hangs on a rule or group that wouldn't be loaded before it."],
				parents: [
					{
						rule_id: 100100,
						file: "etc/rules/100100-auth.xml",
						owner: "deployed",
						kind: "if_sid",
						missing: ["100050"],
						code: 7619,
						blocks: true,
						provided_by: ["base"]
					}
				]
			})
		})
		render()
		await flushPromises()
		await click($("deploy-to-review"))
		await click(buttonNamed("Add base to this deploy"))
		expect(api.preview).toHaveBeenLastCalledWith({ packs: ["auth", "base"], files: [] }, expect.anything())
	})

	it("deploys exactly what was reviewed, names the restart, and follows the run to its result", async () => {
		vi.useFakeTimers()
		api.deploy.mockResolvedValue({
			data: { deployment_id: "20261214T200100Z-0a1b2c3d", message: "Deploying 1 file change" }
		})
		api.deployment
			.mockResolvedValueOnce({ data: deployment("running") })
			.mockResolvedValueOnce({ data: deployment("succeeded") })
		const wrapper = render()
		await flushPromises()
		await click($("deploy-to-review"))
		await click($("deploy-continue"))
		expect(text("deploy-confirm")).toContain("The manager restarts on 1 node")
		expect(text("deploy-confirm")).toContain("Deploying restarts the Wazuh manager")
		expect(text("deploy-confirm")).toContain("1 file written for auth, from release 742.")

		await click($("deploy-start"))
		expect(api.deploy).toHaveBeenCalledWith({ packs: ["auth"], files: [], review_token: "d".repeat(64) })
		expect(wrapper.emitted("started")).toHaveLength(1)
		expect(text("deployment-state")).toBe("Running")

		await vi.advanceTimersByTimeAsync(2000)
		await flushPromises()
		expect(api.deployment).toHaveBeenCalledTimes(2)
		expect(text("deployment-state")).toBe("Succeeded")
		expect(wrapper.emitted("finished")).toHaveLength(1)
	})

	it("sends a stale review back with the manager as it is now", async () => {
		const fresh = preview({ writes: 2, review_token: "e".repeat(64) })
		api.deploy.mockRejectedValue({
			response: {
				status: 409,
				data: {
					message:
						"The manager or the release changed since this review: nothing was deployed. Review the new preview.",
					preview: fresh
				}
			}
		})
		render()
		await flushPromises()
		await click($("deploy-to-review"))
		await click($("deploy-continue"))
		await click($("deploy-start"))
		expect(text("deploy-stale")).toContain("changed since this review: nothing was deployed")
		expect(text("deploy-review-summary")).toBe("1 pack from release 742: 2 files written.")
		expect(api.deployment).not.toHaveBeenCalled()
	})
})
