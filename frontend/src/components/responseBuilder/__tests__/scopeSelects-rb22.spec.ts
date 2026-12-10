/**
 * RB-22: the customer scope selects (PlaybookSettings' "Scope"/"Customer" and the top bar's Save-as modal) spread
 * WIDE_SELECT, so a long customer name wraps in a menu as wide as it needs instead of being cut at the trigger's width.
 */
import { readFileSync } from "node:fs"
import { join } from "node:path"
import { mount } from "@vue/test-utils"
import { describe, expect, it, vi } from "vitest"
import { defineComponent, h, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import PlaybookSettings from "../PlaybookSettings.vue"
import { WIDE_SELECT } from "../selectMenu"
import TopBar from "../TopBar.vue"

vi.mock("@/api", () => ({ default: { playbooks: { libraryItem: () => Promise.resolve({ data: {} }) } } }))
// RB-32: the top bar measures its own width with a ResizeObserver (a no-op here)
vi.mock("@vueuse/core", () => ({ useWindowSize: () => ({ width: ref(1200), height: ref(800) }), useResizeObserver: () => ({ stop: () => {} }) }))
vi.mock("@/components/common/Icon.vue", () => ({
	default: defineComponent({ name: "Icon", props: { name: String, size: Number }, setup: () => () => h("i", { class: "icon-stub" }) })
}))
vi.mock("naive-ui", () => {
	const passthrough = (name: string, cls: string) => defineComponent({ name, setup: (_p, { slots }) => () => h("div", { class: cls }, slots.default?.()) })
	return {
		NButton: defineComponent({ name: "NButton", setup: (_p, { slots }) => () => h("button", { class: "n-button-stub" }, slots.default?.()) }),
		NButtonGroup: passthrough("NButtonGroup", "n-bgroup"),
		NDropdown: passthrough("NDropdown", "n-dropdown-stub"),
		NDrawer: passthrough("NDrawer", "n-drawer"),
		NDrawerContent: passthrough("NDrawerContent", "n-drawer-content"),
		NDynamicTags: defineComponent({ name: "NDynamicTags", setup: () => () => h("div", { class: "n-dynamic-tags" }) }),
		NInput: defineComponent({ name: "NInput", setup: () => () => h("input", { class: "n-input-stub" }) }),
		NModal: defineComponent({
			name: "NModal",
			props: { show: Boolean },
			setup: (p, { slots }) => () => (p.show ? h("div", { class: "n-modal-stub" }, [slots.default?.(), slots.footer?.()]) : null)
		}),
		NPopover: defineComponent({ name: "NPopover", setup: (_p, { slots }) => () => h("div", { class: "n-popover-stub" }, [slots.trigger?.(), slots.default?.()]) }),
		// records the menu props it was given (naive's own defaults: true, true, none)
		NSelect: defineComponent({
			name: "NSelect",
			props: {
				value: { type: String, default: null },
				options: { type: Array, default: () => [] },
				consistentMenuWidth: { type: Boolean, default: true },
				virtualScroll: { type: Boolean, default: true },
				menuProps: { type: Object, default: null }
			},
			setup: p => () =>
				h("div", {
					"class": "n-select-stub",
					"data-cmw": String(p.consistentMenuWidth),
					"data-vs": String(p.virtualScroll),
					"data-menu-class": String((p.menuProps as { class?: string } | null)?.class ?? "")
				})
		})
	}
})

function expectWide(el: { attributes: (k: string) => string | undefined; classes: () => string[] }) {
	// the chosen customer wraps in the trigger too (tokens.scss .rb-wrap-trigger), not only in the menu
	expect(el.classes()).toContain("rb-wrap-trigger")
	expect(el.attributes("data-cmw")).toBe(String(WIDE_SELECT.consistentMenuWidth))
	expect(el.attributes("data-vs")).toBe(String(WIDE_SELECT.virtualScroll))
	expect(el.attributes("data-menu-class")).toBe(WIDE_SELECT.menuProps.class)
	expect(WIDE_SELECT.menuProps.class).toBe("rb-scope rb-wide-menu")
}

const OPTIONS = [{ label: "Acme Corporation of the Very Long Name Holdings International (acme)", value: "acme" }]

describe("scope selects keep long customer names (RB-22)", () => {
	it("playbookSettings' scope select spreads WIDE_SELECT", () => {
		const c = {
			settingsOpen: ref(true),
			pbName: ref("My playbook"),
			pbDescription: ref(""),
			pbTags: ref([]),
			pbScope: ref<string | null>("acme"),
			pbCreatedBy: ref<string | null>("alice"),
			pbUpdatedAt: ref<string | null>(null),
			loadedId: ref<string | null>(null),
			isSavedPlaybook: ref(false),
			sourceLabelText: ref("New"),
			nodes: ref([]),
			savedPlaybooks: ref([]),
			customerCode: ref("acme"),
			pbStoredScope: ref<string | null>(null),
			pbUsedBy: ref<number | null>(0),
			defaultSaveScope: ref<string | null>("acme"),
			isAdmin: ref(false),
			scopeOptions: ref(OPTIONS),
			loadScopeCustomers: vi.fn()
		}
		const w = mount(PlaybookSettings, { global: { provide: { [BuilderKey]: c } } })
		const sel = w.find("#rb-set-scope")
		expect(sel.exists()).toBe(true)
		expectWide(sel)
		w.unmount()
	})

	it("the top bar's Save-as scope select spreads WIDE_SELECT", () => {
		const c = {
			alertSummary: ref(null),
			chips: ref([]),
			appsView: ref(false),
			approvalsView: ref(false),
			editorCovered: ref(false),
			approvalsQueue: { badge: ref(0), badgeMore: ref(false) },
			apps: { showEditor: vi.fn(), enterApps: vi.fn(), enterApprovals: vi.fn() },
			showRunInputs: vi.fn(),
			openLibrary: vi.fn(),
			nodes: ref([{ id: "a" }]),
			running: ref(false),
			launch: vi.fn(),
			summaryButton: ref("hidden"),
			summaryButtonLabel: ref("Post summary"),
			summaryPostedHint: ref(""),
			postingSummary: ref(false),
			runAlertId: ref<number | null>(null),
			postSummary: vi.fn(),
			clearAll: vi.fn(),
			banners: ref([]),
			loadedKind: ref("new"),
			sourceLabelText: ref("New"),
			pbName: ref("Mine"),
			pbScope: ref<string | null>(null),
			isDirty: ref(false),
			issues: ref([]),
			issueCount: ref(0),
			selectIssueBlock: vi.fn(),
			settingsOpen: ref(false),
			saving: ref(false),
			saveOrSaveAs: vi.fn(),
			openSaveAs: vi.fn(),
			saveAsCopy: vi.fn(),
			exportJson: vi.fn(),
			saveAsOpen: ref(true),
			saveName: ref("Mine"),
			launchGuarded: vi.fn(),
			customerCode: ref(""),
			isSavedPlaybook: ref(false),
			isAdmin: ref(false),
			canUpdateInPlace: ref(false),
			scopeOptions: ref(OPTIONS),
			saveAsScope: ref<string | null>(null),
			pbStoredScope: ref<string | null>(null),
			pbCreatedBy: ref<string | null>(null),
			issuesOpen: ref(false),
			validating: ref(false),
			validateNow: vi.fn(),
			issueCheckedClean: ref(false),
			issueCheckPartial: ref(false),
			runOrderIds: ref<string[]>([])
		}
		const w = mount(TopBar, { global: { provide: { [BuilderKey]: c } } })
		const sel = w.find("#rb-saveas-scope")
		expect(sel.exists()).toBe(true)
		expectWide(sel)
		w.unmount()
	})

	it("tokens.scss lets a rb-wrap-trigger select's chosen value wrap: height grows, overlay in the flow, no ellipsis", () => {
		const css = readFileSync(join(__dirname, "..", "tokens.scss"), "utf8")
		const at = css.indexOf(".rb-wrap-trigger .n-base-selection .n-base-selection-label {")
		expect(at).toBeGreaterThan(-1)
		const block = css.slice(at)
		expect(block).toMatch(/\.n-base-selection-label \{\s*height: auto;\s*min-height: var\(--n-height\);/)
		expect(block).toMatch(/> \.n-base-selection-overlay \{[^}]*position: relative;[^}]*white-space: normal;/)
		expect(block).toMatch(/:has\(> \.n-base-selection-overlay\) > \.n-base-selection-input \{\s*position: absolute;/)
		expect(block).toMatch(/\.n-base-selection-overlay__wrapper,\s*\.rb-wrap-trigger \.n-base-selection \.n-base-selection-input__content \{[^}]*white-space: normal;[^}]*text-overflow: clip;[^}]*overflow-wrap: anywhere;/)
		expect(block).not.toMatch(/text-overflow:\s*ellipsis/)
	})
})
