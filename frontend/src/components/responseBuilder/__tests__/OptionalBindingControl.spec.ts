/**
 * CF-8: the Optional switch of a block-output binding and its "If it didn't run:" default (OptionalBindingControl):
 * shown only where the server allows it, disabled with the server's fixed text on block_status / block_error and on a
 * block that feeds a change action, the default counted in code points and capped by the catalogue's
 * binding_default_max, an unsafe stored default named, and stray keys clearable. Mounted over stub builder contexts
 * (one without nodes, edges or cat, as BindingField's and DatapathPicker's specs provide).
 */
import type { PlaybookBinding, PlaybookNodeInputDef } from "@/types/playbooks.d"
import type { FlowNode } from "@/views/responseBuilder/useBuilder"
import { mount } from "@vue/test-utils"
import { NInput, NSwitch } from "naive-ui"
import { describe, expect, it, vi } from "vitest"
import { computed, ref } from "vue"
import { BuilderKey } from "@/views/responseBuilder/useBuilder"
import OptionalBindingControl from "../OptionalBindingControl.vue"
import { OPTIONAL_HELP, OPTIONAL_NOT_OFFERED, OPTIONAL_SWITCH_LABEL, OPTIONAL_TEXTS, refusedInputText } from "../optionalBindings"

function block(id: string, type: string, bindings: Record<string, PlaybookBinding> = {}, risk = "read"): FlowNode {
	return {
		id,
		type: "playbook",
		position: { x: 0, y: 0 },
		data: {
			def: { type, label: type, category: "logic", description: "", inputs: [], required_scopes: [], output_kind: "result", risk },
			bindings,
			params: {},
			foreach: null,
			result: null
		}
	}
}

const INPUT: PlaybookNodeInputDef = { name: "value1", label: "Value 1", kind: "entity", required: false, optional_allowed: true }

let writers: Record<string, ReturnType<typeof vi.fn>>

function ctx(nodes: FlowNode[], edges: { id: string; source: string; target: string }[] = [], full = true, max = 1000) {
	writers = { setNodeRefOptional: vi.fn(), setNodeRefDefault: vi.fn(), clearNodeRefOptional: vi.fn() }
	if (!full) return { ...writers }
	return { nodes: ref(nodes), edges: ref(edges), cat: { bindingDefaultMax: computed(() => max) }, ...writers }
}

function render(node: FlowNode, input: PlaybookNodeInputDef | null = INPUT, context: Record<string, unknown> = ctx([node])) {
	return mount(OptionalBindingControl, { props: { node, input }, global: { provide: { [BuilderKey]: context } } })
}

describe("optionalBindingControl", () => {
	it("shows the switch and its help for an allowed block-output binding; nothing for a disallowed input or an entity binding", () => {
		const reader = block("f", "format", { value1: { node: "a", path: "text" } })
		const w = render(reader)
		expect(w.find("[data-test='optional-binding']").exists()).toBe(true)
		expect(w.text()).toContain(OPTIONAL_HELP)
		// named by its effect, never the bare "Optional" the field header uses for "not required"
		expect(w.find(".rb-ob-label").text()).toBe(OPTIONAL_SWITCH_LABEL)
		expect(w.findComponent(NSwitch).attributes("aria-label")).toBe(`${OPTIONAL_SWITCH_LABEL}: Value 1`)
		expect(w.findComponent(NSwitch).props("value")).toBe(false)
		expect(w.find("[data-test='optional-default']").exists()).toBe(false)
		expect(render(reader, { ...INPUT, optional_allowed: false }).find("[data-test='optional-binding-root']").exists()).toBe(false)
		expect(render(reader, { ...INPUT, optional_allowed: undefined }).find("[data-test='optional-binding-root']").exists()).toBe(false)
		expect(render(block("f", "format", { value1: { entity: "ip" } })).find("[data-test='optional-binding-root']").exists()).toBe(false)
	})

	it("works over a stub context without nodes, edges or cat (max falls back to 1000)", () => {
		const reader = block("f", "format", { value1: { node: "a", path: "text", optional: true, default: "abc" } })
		const w = render(reader, INPUT, ctx([], [], false))
		expect(w.find("[data-test='optional-count']").text()).toBe("3 / 1,000")
	})

	it("toggling calls setNodeRefOptional; the field shows only when on, counted in code points", async () => {
		const off = block("f", "format", { value1: { node: "a", path: "text" } })
		const w = render(off)
		w.findComponent(NSwitch).vm.$emit("update:value", true)
		expect(writers.setNodeRefOptional).toHaveBeenCalledWith(off, "value1", true)
		const emoji = "\u{1F600}\u{1F600}x"
		const on = block("f", "format", { value1: { node: "a", path: "text", optional: true, default: emoji } })
		const v = render(on)
		const field = v.findComponent(NInput)
		expect(field.exists()).toBe(true)
		// the limit is enforced by allow-input (so an edit that shortens an over-long default is taken), not maxlength
		expect(field.props("maxlength")).toBeUndefined()
		expect(field.props("value")).toBe(emoji)
		expect(v.find("[data-test='optional-count']").text()).toBe("3 / 1,000")
		expect(v.text()).toContain("If it didn't run:")
		field.vm.$emit("update:value", "fallback text")
		expect(writers.setNodeRefDefault).toHaveBeenCalledWith(on, "value1", "fallback text")
	})

	it("allow-input refuses a typed tab or newline and says so; a stored unsafe character can be typed beside or deleted", async () => {
		const on = block("f", "format", { value1: { node: "a", path: "text", optional: true, default: "ok" } })
		const w0 = render(on)
		const allow = w0.findComponent(NInput).props("allowInput") as (v: string) => boolean
		expect(allow("ok fine")).toBe(true)
		expect(allow("a\tb")).toBe(false)
		await w0.vm.$nextTick()
		expect(w0.find("[data-test='optional-refused']").text()).toBe(refusedInputText(1000))
		// the next edit that is taken clears the message
		expect(allow("ok fine")).toBe(true)
		await w0.vm.$nextTick()
		expect(w0.find("[data-test='optional-refused']").exists()).toBe(false)
		expect(allow("a\nb")).toBe(false)
		expect(allow("a\u200Bb")).toBe(false)

		const bad = block("f", "format", { value1: { node: "a", path: "text", optional: true, default: "a\t\tb" } })
		const w = render(bad)
		expect(w.find("[data-test='optional-problem']").text()).toBe(OPTIONAL_TEXTS.invalid_binding_default)
		const allowBad = w.findComponent(NInput).props("allowInput") as (v: string) => boolean
		expect(allowBad("a\tb")).toBe(true)
		// typing an ordinary character beside a stored unsafe one is taken (the count doesn't grow)
		expect(allowBad("a\t\tbc")).toBe(true)
		expect(allowBad("a\t\t\tb")).toBe(false)

		const zw = block("f", "format", { value1: { node: "a", path: "text", optional: true, default: "a\u200Bb" } })
		const allowZw = render(zw).findComponent(NInput).props("allowInput") as (v: string) => boolean
		expect(allowZw("a\u200Bbc")).toBe(true)
	})

	it("refuses a paste over the limit with a message, and takes every edit that shortens a stored over-long default", async () => {
		const on = block("f", "format", { value1: { node: "a", path: "text", optional: true, default: "" } })
		const w = render(on)
		const allow = w.findComponent(NInput).props("allowInput") as (v: string) => boolean
		expect(allow("x".repeat(1000))).toBe(true)
		expect(allow("\u{1F600}".repeat(1000))).toBe(true)
		expect(allow("x".repeat(1200))).toBe(false)
		await w.vm.$nextTick()
		expect(w.find("[data-test='optional-refused']").text()).toBe(refusedInputText(1000))

		const long = block("f", "format", { value1: { node: "a", path: "text", optional: true, default: "y".repeat(1200) } })
		const lw = render(long)
		expect(lw.find("[data-test='optional-problem']").text()).toBe(OPTIONAL_TEXTS.invalid_binding_default)
		const allowLong = lw.findComponent(NInput).props("allowInput") as (v: string) => boolean
		expect(allowLong("y".repeat(1199))).toBe(true)
		expect(allowLong("y".repeat(1201))).toBe(false)
	})

	it("takes its limit from the catalogue's binding_default_max", async () => {
		const reader = block("f", "format", { value1: { node: "a", path: "text", optional: true, default: "abc" } })
		const w = render(reader, INPUT, ctx([reader], [], true, 50))
		expect(w.find("[data-test='optional-count']").text()).toBe("3 / 50")
		const allow = w.findComponent(NInput).props("allowInput") as (v: string) => boolean
		expect(allow("z".repeat(50))).toBe(true)
		expect(allow("z".repeat(51))).toBe(false)
		await w.vm.$nextTick()
		expect(w.find("[data-test='optional-refused']").text()).toBe(refusedInputText(50))
		// over the server's limit, the problem line names it too
		const over = block("f", "format", { value1: { node: "a", path: "text", optional: true, default: "z".repeat(51) } })
		expect(render(over, INPUT, ctx([over], [], true, 50)).find("[data-test='optional-problem']").text()).toBe(OPTIONAL_TEXTS.invalid_binding_default)
	})

	it("is disabled with the server's text on block_status and on a reader that feeds a change action", () => {
		const meta = render(block("f", "format", { value1: { node: "a", path: "block_status" } }))
		expect(meta.findComponent(NSwitch).props("disabled")).toBe(true)
		expect(meta.find("[data-test='optional-reason']").text()).toBe(OPTIONAL_TEXTS.optional_meta_path)

		const reader = block("f", "format", { value1: { node: "a", path: "text" } })
		const cmd = block("cmd", "velociraptor_command", {}, "change")
		const reach = render(reader, INPUT, ctx([block("a", "virustotal_ioc"), reader, cmd], [{ id: "e1", source: "f", target: "cmd" }]))
		expect(reach.findComponent(NSwitch).props("disabled")).toBe(true)
		expect(reach.find("[data-test='optional-reason']").text()).toBe(OPTIONAL_TEXTS.optional_reaches_change)
		// a reader downstream of the change is free
		const after = render(reader, INPUT, ctx([reader, cmd], [{ id: "e1", source: "cmd", target: "f" }]))
		expect(after.findComponent(NSwitch).props("disabled")).toBe(false)
	})

	it("offers to clear stray keys, with the matching server text", async () => {
		const stray = block("f", "format", { value1: { node: "a", path: "text", default: "orphan" } })
		const w = render(stray)
		expect(w.find("[data-test='optional-stray']").text()).toBe(OPTIONAL_TEXTS.default_without_optional)
		await w.find("[data-test='optional-clear']").trigger("click")
		expect(writers.clearNodeRefOptional).toHaveBeenCalledWith(stray, "value1")
		const onChange = block("c", "velociraptor_command", { command: { node: "a", optional: true } }, "change")
		const c = render(onChange, { ...INPUT, name: "command", optional_allowed: false })
		expect(c.find("[data-test='optional-binding']").exists()).toBe(false)
		expect(c.find("[data-test='optional-stray']").text()).toBe(OPTIONAL_TEXTS.optional_not_allowed_on_change)
		// an input the server refuses (a Prompt's question): offer to clear
		const prompt = block("p", "prompt", { question: { node: "a", path: "text", optional: true } })
		const q = render(prompt, { name: "question", label: "Question", kind: "literal", required: true, optional_allowed: false })
		expect(q.find("[data-test='optional-stray']").text()).toBe(OPTIONAL_NOT_OFFERED)
	})

	it("treats an absent optional_allowed as unknown: no switch, and no warning to clear a binding the server accepts", () => {
		const reader = block("f", "format", { "arg.x": { node: "a", path: "text", optional: true, default: "none" } })
		const w = render(reader, { name: "arg.x", label: "x", kind: "literal", required: false })
		expect(w.find("[data-test='optional-binding-root']").exists()).toBe(false)
	})
})
