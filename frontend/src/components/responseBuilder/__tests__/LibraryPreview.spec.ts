/**
 * LibraryPreview: a library row's flow, read only, in the library's preview column. The graph is read from the library
 * (never loaded into the editor), laid out top to bottom, each block a small card with its category tile and its name
 * as the playbook names it, a lock on a block that needs an approval, the branch of an edge said in words. What it
 * holds is said as tags (blocks, approvals), with the caller's own beside them. A failed read says so and offers Retry.
 */
import { flushPromises, mount } from "@vue/test-utils"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import LibraryPreview from "../LibraryPreview.vue"

const libraryItem = vi.fn()
vi.mock("@/api", () => ({ default: { playbooks: { libraryItem: (id: string) => libraryItem(id) } } }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: p => () => h("i", { "class": "icon-stub", "data-icon": p.name }) })
}))

const GRAPH = {
	nodes: [
		{ id: "a", type: "velociraptor_collect", inputs: {}, name: "Collect process list" },
		{ id: "d", type: "decision", inputs: {} },
		{ id: "q", type: "quarantine_host", inputs: {}, name: "Quarantine host" },
		{ id: "c", type: "alert_comment", inputs: {}, name: "Add comment" }
	],
	edges: [
		{ source: "a", target: "d" },
		{ source: "d", target: "q", branch: "true" },
		{ source: "d", target: "c", branch: "false" },
		// an edge to a block the graph doesn't hold is never drawn
		{ source: "q", target: "gone" }
	]
}

function ctx() {
	return {
		nodeTypes: ref([
			{ type: "velociraptor_collect", label: "Collect an artifact", icon: "carbon:download", risk: "read", category: "investigate" },
			{ type: "decision", label: "Decision", icon: "carbon:branch", risk: "read", category: "logic" },
			{ type: "quarantine_host", label: "Quarantine", icon: "carbon:locked", risk: "change", category: "response" },
			{ type: "alert_comment", label: "Comment", icon: "carbon:chat", risk: "write", category: "action" }
		])
	}
}

async function render(id = "template:x") {
	const w = mount(LibraryPreview, { props: { id, name: "Isolate host" }, global: { provide: { [BuilderKey]: ctx() } } })
	await flushPromises()
	return w
}

describe("libraryPreview", () => {
	beforeEach(() => {
		libraryItem.mockReset()
		libraryItem.mockResolvedValue({ data: { playbook: { id: "template:x", name: "Isolate host", graph: GRAPH } } })
	})

	it("reads the playbook from the library and names the region after it", async () => {
		const w = await render()
		expect(libraryItem).toHaveBeenCalledWith("template:x")
		expect(w.find('[data-test="lib-preview"]').attributes("aria-label")).toBe("Preview of Isolate host")
	})

	it("says when it last ran, and nothing when the server gives no run", async () => {
		expect((await render()).find('[data-test="lib-preview-last-run"]').exists()).toBe(false)
		const at = new Date()
		at.setHours(10, 42, 0, 0)
		const last_run = { at: at.toISOString(), status: "completed", simulated: true }
		libraryItem.mockResolvedValue({ data: { playbook: { id: "template:x", name: "Isolate host", graph: GRAPH, last_run } } })
		expect((await render()).find('[data-test="lib-preview-last-run"]').text()).toBe("Last run today 10:42 · simulated")
	})

	it("draws every block once, named as the playbook names it (else its type's label)", async () => {
		const w = await render()
		const names = w.findAll(".rb-libprev-name").map(n => n.text())
		expect(names.sort()).toEqual(["Add comment", "Collect process list", "Decision", "Quarantine host"])
	})

	it("marks the block that needs an approval, in words too, and counts them in the facts", async () => {
		const w = await render()
		const locked = w.findAll(".rb-libprev-node").filter(n => n.find(".rb-libprev-lock").exists())
		expect(locked).toHaveLength(1)
		expect(locked[0].text()).toContain("Quarantine host")
		expect(locked[0].text()).toContain("needs approval")
		// what it holds, as tags: the approvals in the warning tone with a lock (the column around it says "Read only")
		const facts = w.find('[data-test="lib-preview-facts"]')
		expect(facts.findAll(".rbc-tag").map(t => t.text())).toEqual(["4 blocks", "1 approval"])
		const approvals = facts.findAll(".rbc-tag")[1]
		expect(approvals.classes()).toContain("rbc-tag--warn")
		expect(approvals.find(".icon-stub").attributes("data-icon")).toBe("carbon:locked")
	})

	it("draws each block as a small card with its category tile", async () => {
		const w = await render()
		const tile = (label: string) => w.findAll(".rb-libprev-node").find(n => n.text().includes(label))?.find(".rbc-tile")
		expect(tile("Collect process list")?.classes()).toContain("rbc-cat-investigate")
		expect(tile("Decision")?.classes()).toContain("rbc-cat-logic")
		expect(tile("Quarantine host")?.classes()).toContain("rbc-cat-change")
		expect(tile("Add comment")?.classes()).toContain("rbc-cat-write")
		expect(tile("Decision")?.find(".icon-stub").attributes("data-icon")).toBe("carbon:branch")
	})

	it("shows the caller's tags beside its own, also while the flow is being read", async () => {
		let release: (v: unknown) => void = () => {}
		libraryItem.mockImplementationOnce(() => new Promise(r => (release = r)))
		const w = mount(LibraryPreview, {
			props: { id: "template:x", name: "Isolate host" },
			slots: { tags: () => h("span", { class: "rbc-tag own-tag" }, "May not run") },
			global: { provide: { [BuilderKey]: ctx() } }
		})
		await flushPromises()
		expect(w.text()).toContain("Reading the playbook")
		expect(w.find('[data-test="lib-preview-facts"]').findAll(".rbc-tag").map(t => t.text())).toEqual(["May not run"])
		release({ data: { playbook: { id: "template:x", name: "Isolate host", graph: GRAPH } } })
		await flushPromises()
		expect(w.find('[data-test="lib-preview-facts"]').findAll(".rbc-tag").map(t => t.text())).toEqual(["4 blocks", "1 approval", "May not run"])
	})

	it("two approvals read in the plural", async () => {
		libraryItem.mockResolvedValueOnce({
			data: { playbook: { id: "p", name: "Two", graph: { nodes: [{ id: "a", type: "quarantine_host", inputs: {} }, { id: "b", type: "quarantine_host", inputs: {} }], edges: [] } } }
		})
		const w = await render("p")
		expect(w.find('[data-test="lib-preview-facts"]').findAll(".rbc-tag").map(t => t.text())).toEqual(["2 blocks", "2 approvals"])
	})

	it("draws only the edges whose two ends exist, and says a branch in words", async () => {
		const w = await render()
		expect(w.findAll(".rb-libprev-edges path:not(.rb-libprev-spine)")).toHaveLength(3)
		expect(w.findAll(".rb-libprev-branch").map(b => b.text()).sort()).toEqual(["false", "true"])
	})

	it("lays the flow out top to bottom: a block sits below the block it follows", async () => {
		const w = await render()
		const top = (label: string) =>
			Number.parseFloat((w.findAll(".rb-libprev-node").find(n => n.text().includes(label))?.element as HTMLElement).style.top)
		expect(top("Decision")).toBeGreaterThan(top("Collect process list"))
		expect(top("Quarantine host")).toBeGreaterThan(top("Decision"))
		expect(top("Add comment")).toBe(top("Quarantine host"))
	})

	it("runs from Start, above the first block, to End, below the last ones", async () => {
		const w = await render()
		const top = (s: string) => Number.parseFloat((w.find(s).element as HTMLElement).style.top)
		const tops = w.findAll(".rb-libprev-node").map(n => Number.parseFloat((n.element as HTMLElement).style.top))
		expect(w.find('[data-test="lib-preview-start"]').text()).toBe("Start")
		expect(top('[data-test="lib-preview-start"]')).toBeLessThan(Math.min(...tops))
		expect(top('[data-test="lib-preview-end"]')).toBeGreaterThan(Math.max(...tops))
		// one line from Start to the root, one from each of the two last blocks to End
		expect(w.findAll(".rb-libprev-spine")).toHaveLength(3)
	})

	it("a failed read says so and Retry reads again", async () => {
		libraryItem.mockRejectedValueOnce(new Error("boom"))
		const w = await render()
		expect(w.text()).toContain("The playbook couldn't be read.")
		expect(w.find(".rb-libprev-node").exists()).toBe(false)
		await w.find('[data-test="lib-preview-retry"]').trigger("click")
		await flushPromises()
		expect(libraryItem).toHaveBeenCalledTimes(2)
		expect(w.findAll(".rb-libprev-node")).toHaveLength(4)
	})

	it("an answer without the playbook is a failed read, and an empty graph says it has no blocks", async () => {
		libraryItem.mockResolvedValueOnce({ data: { playbook: null } })
		const none = await render()
		expect(none.text()).toContain("The playbook couldn't be read.")
		libraryItem.mockResolvedValueOnce({ data: { playbook: { id: "p", name: "Empty", graph: { nodes: [], edges: [] } } } })
		const empty = await render("p")
		expect(empty.text()).toContain("This playbook has no blocks.")
		expect(empty.find('[data-test="lib-preview-facts"]').text()).toContain("0 blocks")
	})

	it("reads again when the row it previews changes, and drops an older answer that lands late", async () => {
		let release: (v: unknown) => void = () => {}
		libraryItem.mockImplementationOnce(() => new Promise(r => (release = r)))
		const w = mount(LibraryPreview, { props: { id: "slow", name: "Slow" }, global: { provide: { [BuilderKey]: ctx() } } })
		await w.setProps({ id: "template:x", name: "Isolate host" })
		await flushPromises()
		expect(w.findAll(".rb-libprev-node")).toHaveLength(4)
		release({ data: { playbook: { id: "slow", name: "Slow", graph: { nodes: [], edges: [] } } } })
		await flushPromises()
		expect(w.findAll(".rb-libprev-node")).toHaveLength(4)
	})
})
