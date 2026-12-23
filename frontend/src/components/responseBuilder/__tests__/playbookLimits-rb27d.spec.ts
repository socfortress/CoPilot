/**
 * RB-27D: the builder's fields hold the analyst to the server's playbook limits while typing (served on /node-types as
 * `playbook_limits`, the defaults from an older backend), and say what a Save would refuse in a playbook already over
 * them, by position, never quoting the tag.
 */
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { computed, defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import { DEFAULT_FIELD_LIMITS, descriptionWarning, fieldLimitsFrom, tagsWarning } from "../playbookLimits"
import PlaybookSettings from "../PlaybookSettings.vue"

vi.mock("@/api", () => ({ default: { playbooks: {} } }))
// the Details disclosure draws a chevron: the icon itself is not under test
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("@vueuse/core", () => ({ useWindowSize: () => ({ width: ref(1200), height: ref(800) }) }))
vi.mock("naive-ui", () => ({
	NDrawer: defineComponent({ name: "NDrawer", setup: (_p, { slots }) => () => h("div", slots.default?.()) }),
	NDrawerContent: defineComponent({ name: "NDrawerContent", setup: (_p, { slots }) => () => h("div", slots.default?.()) }),
	NDynamicTags: defineComponent({
		name: "NDynamicTags",
		props: { value: { type: Array, default: () => [] }, max: Number, inputProps: Object },
		setup: p => () => h("div", { "class": "tags-stub", "data-max": p.max, "data-input": JSON.stringify(p.inputProps ?? {}) })
	}),
	NInput: defineComponent({
		name: "NInput",
		props: { value: String, type: String, maxlength: Number, showCount: Boolean, id: String },
		setup: p => () => h("input", { "class": "n-input-stub", "data-type": p.type ?? "", "data-maxlength": p.maxlength, "data-count": String(p.showCount) })
	}),
	NSelect: defineComponent({ name: "NSelect", setup: () => () => h("select") })
}))

function ctx(over: Record<string, unknown> = {}) {
	return {
		settingsOpen: ref(true),
		pbName: ref("P"),
		pbDescription: ref("d"),
		pbTags: ref(["ir"]),
		pbScope: ref<string | null>("acme"),
		pbStoredScope: ref<string | null>("acme"),
		pbCreatedBy: ref<string | null>(null),
		pbUpdatedAt: ref<string | null>(null),
		pbUsedBy: ref<number | null>(0),
		isAdmin: ref(true),
		scopeOptions: ref([]),
		loadScopeCustomers: vi.fn(),
		defaultSaveScope: ref<string | null>(null),
		isSavedPlaybook: ref(true),
		sourceLabelText: ref("Saved"),
		nodes: ref([]),
		...over
	}
}

describe("playbook field limits (RB-27D)", () => {
	it("takes the served limits, else the server's own defaults", () => {
		expect(fieldLimitsFrom(undefined)).toEqual(DEFAULT_FIELD_LIMITS)
		expect(DEFAULT_FIELD_LIMITS).toEqual({ description_max: 4000, tags_max: 20, tag_max: 50, entity_value_max: 8192 })
		expect(fieldLimitsFrom({ description_max: 10, tags_max: 0, tag_max: 2.5, entity_value_max: 99 })).toEqual({
			description_max: 10,
			tags_max: 20,
			tag_max: 50,
			entity_value_max: 99
		})
	})

	it("says what a Save would refuse, by position, never the tag", () => {
		const limits = DEFAULT_FIELD_LIMITS
		expect(tagsWarning(["ok"], limits)).toBe("")
		const secret = "SECRETTAG".repeat(10)
		const warn = tagsWarning(["ok", secret], limits)
		expect(warn).toBe("Tag 2 is longer than 50 characters. Shorten it before saving.")
		expect(warn).not.toContain("SECRET")
		expect(tagsWarning(Array.from({ length: 21 }, (_, i) => `t${i}`), limits)).toContain("at most 20 tags")
		expect(descriptionWarning("x".repeat(4000), limits)).toBe("")
		expect(descriptionWarning("x".repeat(4001), limits)).toContain("longer than 4,000 characters")
	})

	it("binds the description, tags and their limits in the settings drawer", () => {
		const served = computed(() => fieldLimitsFrom({ description_max: 300, tags_max: 5, tag_max: 12 }))
		const w = mount(PlaybookSettings, {
			global: { provide: { [BuilderKey]: ctx({ cat: { fieldLimits: served }, pbTags: ref(["ok", "x".repeat(13)]) }) } }
		})
		const desc = w.findAll(".n-input-stub").find(i => i.attributes("data-type") === "textarea")
		expect(desc?.attributes("data-maxlength")).toBe("300")
		// the count sits beside the label, never over the text
		expect(desc?.attributes("data-count")).toBe("false")
		expect(w.get("[data-testid='rb-set-desc-count']").text()).toBe("1 / 300")
		const tags = w.get(".tags-stub")
		expect(tags.attributes("data-max")).toBe("5")
		expect(JSON.parse(tags.attributes("data-input") ?? "{}")).toEqual({ maxlength: 12 })
		expect(w.get("[data-testid='rb-set-tags-limit']").text()).toBe("Tag 2 is longer than 12 characters. Shorten it before saving.")
		expect(w.find("[data-testid='rb-set-desc-limit']").exists()).toBe(false)
	})

	it("uses the defaults when the context carries no catalogue", () => {
		const w = mount(PlaybookSettings, { global: { provide: { [BuilderKey]: ctx({ pbDescription: ref("y".repeat(4001)) }) } } })
		const desc = w.findAll(".n-input-stub").find(i => i.attributes("data-type") === "textarea")
		expect(desc?.attributes("data-maxlength")).toBe("4000")
		expect(w.get(".tags-stub").attributes("data-max")).toBe("20")
		expect(w.get("[data-testid='rb-set-desc-limit']").text()).toContain("4,000")
	})
})
