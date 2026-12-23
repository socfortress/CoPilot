/**
 * PlaybookSettings (D18): the gear drawer. Its editable fields bind to the builder-context identity refs, the
 * read-only rows render the source/blocks/created-by/updated facts, and "used as a sub-playbook" is the server's
 * used_by (D36: the same number the library row shows; no graph is read).
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, nextTick, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import PlaybookSettings from "../PlaybookSettings.vue"

const libraryItem = vi.fn()
vi.mock("@/api", () => ({ default: { playbooks: { libraryItem: (id: string) => libraryItem(id) } } }))
// the Details disclosure draws a chevron: the icon itself is not under test
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("@vueuse/core", () => ({ useWindowSize: () => ({ width: ref(1200), height: ref(800) }) }))
vi.mock("naive-ui", () => ({
	NDrawer: defineComponent({ name: "NDrawer", setup: (_p, { slots }) => () => h("div", { class: "n-drawer" }, slots.default?.()) }),
	NDrawerContent: defineComponent({ name: "NDrawerContent", setup: (_p, { slots }) => () => h("div", { class: "n-drawer-content" }, slots.default?.()) }),
	NDynamicTags: defineComponent({ name: "NDynamicTags", props: { value: { type: Array, default: () => [] } }, setup: p => () => h("div", { class: "n-dynamic-tags" }, JSON.stringify(p.value)) }),
	NInput: defineComponent({
		name: "NInput",
		props: { value: String, type: String, size: String, placeholder: String, maxlength: Number, autosize: [Boolean, Object] },
		emits: ["update:value"],
		setup: (p, { emit }) => () => h("input", { class: "n-input-stub", value: p.value, maxlength: p.maxlength, onInput: (e: any) => emit("update:value", e.target.value) })
	}),
	NSelect: defineComponent({
		name: "NSelect",
		props: { value: { type: String, default: null }, options: { type: Array, default: () => [] }, disabled: Boolean, placeholder: String },
		emits: ["update:value"],
		setup: (p, { emit }) => () =>
			h("select", {
				"class": "n-select-stub",
				"data-options": JSON.stringify(p.options),
				"data-value": p.value ?? "<null>",
				"disabled": p.disabled,
				"value": p.value,
				"onChange": (e: any) => emit("update:value", e.target.value)
			})
	})
}))

function ctx(over: Record<string, unknown> = {}) {
	return {
		settingsOpen: ref(true),
		pbName: ref("My playbook"),
		pbDescription: ref("does triage"),
		pbTags: ref(["ir"]),
		pbScope: ref<string | null>(null),
		pbCreatedBy: ref<string | null>("alice"),
		pbUpdatedAt: ref<string | null>("2026-01-01T00:00:00.000Z"),
		loadedId: ref<string | null>("7"),
		isSavedPlaybook: ref(true),
		sourceLabelText: ref("Saved"),
		nodes: ref([{ id: "a" }, { id: "b" }, { id: "c" }]),
		savedPlaybooks: ref([
			{ id: "7", name: "My playbook", updated_at: null },
			{ id: "8", name: "Uses it", updated_at: null },
			{ id: "9", name: "Does not", updated_at: null }
		]),
		customerCode: ref("acme"),
		// D36
		pbStoredScope: ref<string | null>("acme"),
		pbUsedBy: ref<number | null>(0),
		defaultSaveScope: ref<string | null>(null),
		isAdmin: ref(true),
		scopeOptions: ref([
			{ label: "Shared (all customers)", value: "" },
			{ label: "Acme (acme)", value: "acme" }
		]),
		loadScopeCustomers: vi.fn(),
		...over
	}
}

function render(c: Record<string, unknown>) {
	return mount(PlaybookSettings, { global: { provide: { [BuilderKey]: c } } })
}

describe("playbookSettings (D18)", () => {
	it("binds the editable fields and renders the read-only facts", () => {
		libraryItem.mockResolvedValue({ data: { playbook: { graph: { nodes: [] } } } })
		const w = render(ctx())
		const name = w.find("#rb-set-name")
		expect(name.attributes("value")).toBe("My playbook")
		expect(name.attributes("maxlength")).toBe("120")
		expect(w.text()).toContain("Saved") // Source
		expect(w.text()).toContain("3") // Blocks (nodes.length)
		expect(w.text()).toContain("alice") // Created by
	})

	it("an admin's scope select carries the context's options, Shared first", () => {
		libraryItem.mockResolvedValue({ data: { playbook: { graph: { nodes: [] } } } })
		const w = render(ctx())
		const opts = JSON.parse(w.find(".n-select-stub").attributes("data-options") || "[]")
		expect(opts).toEqual([
			{ label: "Shared (all customers)", value: "" },
			{ label: "Acme (acme)", value: "acme" }
		])
		// an admin's null scope reads as Shared
		expect(w.find(".n-select-stub").attributes("data-value")).toBe("")
	})

	it("a non-admin's scope select never offers Shared, and a null scope shows the placeholder (D36)", () => {
		libraryItem.mockResolvedValue({ data: { playbook: { graph: { nodes: [] } } } })
		const w = render(
			ctx({
				isAdmin: ref(false),
				isSavedPlaybook: ref(false),
				loadedId: ref(null),
				pbStoredScope: ref(null),
				scopeOptions: ref([{ label: "Acme (acme)", value: "acme" }])
			})
		)
		const sel = w.find(".n-select-stub")
		expect(JSON.parse(sel.attributes("data-options") || "[]")).toEqual([{ label: "Acme (acme)", value: "acme" }])
		expect(sel.attributes("data-value")).toBe("<null>")
		expect(sel.attributes("disabled")).toBeUndefined()
		expect(w.find('[data-testid="rb-set-shared-note"]').exists()).toBe(false)
	})

	it("a non-admin on a stored shared playbook sees the scope locked with a note (D36)", () => {
		libraryItem.mockResolvedValue({ data: { playbook: { graph: { nodes: [] } } } })
		const w = render(ctx({ isAdmin: ref(false), pbStoredScope: ref(null), scopeOptions: ref([{ label: "Acme (acme)", value: "acme" }]) }))
		const sel = w.find(".n-select-stub")
		expect(sel.attributes("disabled")).toBeDefined()
		expect(sel.attributes("data-value")).toBe("")
		expect(w.find('[data-testid="rb-set-shared-note"]').text()).toContain("Only an admin can change a shared playbook")
	})

	it("opening the drawer loads the caller's customers (D36)", async () => {
		libraryItem.mockResolvedValue({ data: { playbook: { graph: { nodes: [] } } } })
		const loadScopeCustomers = vi.fn()
		const c = ctx({ settingsOpen: ref(false), loadScopeCustomers })
		render(c)
		;(c.settingsOpen as any).value = true
		await nextTick()
		expect(loadScopeCustomers).toHaveBeenCalledTimes(1)
	})

	it("shows the server's used_by and reads no graph (D36)", () => {
		const w = render(ctx({ pbUsedBy: ref(3) }))
		expect(w.find('[data-testid="rb-set-used-by"]').text()).toBe("3 playbooks")
		expect(libraryItem).not.toHaveBeenCalled()
	})

	it("used_by: one playbook, and a dash when it wasn't sent (D36)", () => {
		expect(render(ctx({ pbUsedBy: ref(1) })).find('[data-testid="rb-set-used-by"]').text()).toBe("1 playbook")
		expect(render(ctx({ pbUsedBy: ref(null) })).find('[data-testid="rb-set-used-by"]').text()).toBe("—")
	})

	it("an unsaved canvas shows the scope Save would use: the customer in context (D36)", () => {
		const nonAdmin = render(
			ctx({
				isAdmin: ref(false),
				isSavedPlaybook: ref(false),
				loadedId: ref(null),
				pbStoredScope: ref(null),
				defaultSaveScope: ref("acme"),
				scopeOptions: ref([{ label: "Acme (acme)", value: "acme" }])
			})
		)
		expect(nonAdmin.find(".n-select-stub").attributes("data-value")).toBe("acme")
		const admin = render(ctx({ isSavedPlaybook: ref(false), loadedId: ref(null), pbStoredScope: ref(null), defaultSaveScope: ref("acme") }))
		expect(admin.find(".n-select-stub").attributes("data-value")).toBe("acme")
	})

	it("an admin's Shared pick is kept as \"\" (explicit Shared); a customer pick is the code (D36)", () => {
		const pbScope = ref<string | null>(null)
		const w = render(ctx({ pbScope, isSavedPlaybook: ref(false), loadedId: ref(null), pbStoredScope: ref(null), defaultSaveScope: ref("acme") }))
		w.findComponent({ name: "NSelect" }).vm.$emit("update:value", "")
		expect(pbScope.value).toBe("")
		w.findComponent({ name: "NSelect" }).vm.$emit("update:value", "acme")
		expect(pbScope.value).toBe("acme")
	})

	it("a non-admin's empty pick clears the scope, never Shared (D36)", () => {
		const pbScope = ref<string | null>("acme")
		const w = render(ctx({ pbScope, isAdmin: ref(false), isSavedPlaybook: ref(false), loadedId: ref(null), pbStoredScope: ref(null) }))
		w.findComponent({ name: "NSelect" }).vm.$emit("update:value", "")
		expect(pbScope.value).toBeNull()
	})
})
