// RB-20: a visible label names a naive-ui select for a screen reader. NSelect passes attributes to its root
// `.n-select` div, which takes no focus and has no role, so aria-labelledby there names nothing. Tab lands on the
// selection's `.n-base-selection-label` (tabindex 0, whether or not the select is filterable): this directive gives
// that element the name (aria-labelledby), a role (combobox, with aria-haspopup and aria-expanded, which a combobox
// needs) once mounted, and again whenever naive re-renders its contents. Use: `v-select-label="{ labelledby, expanded }"`
// on the NSelect, `expanded` kept from its `@update:show`. RB-33: an optional `describedby` (space-separated ids) ties the
// select's help, error or note text to the same focusable element; it is removed when absent.
import type { Directive } from "vue"

export interface SelectLabelValue {
	/** The id of the visible label element. */
	labelledby: string
	/** Whether the select's menu is open. */
	expanded?: boolean
	/** RB-33: the ids (space-separated) of the text that describes the select: its help, error or note. */
	describedby?: string
}

/** The element that takes keyboard focus in a naive-ui single select. */
export const SELECT_FOCUS_SELECTOR = ".n-base-selection-label"

const values = new WeakMap<HTMLElement, SelectLabelValue>()
const observers = new WeakMap<HTMLElement, MutationObserver>()

function setAttr(el: HTMLElement, name: string, value: string) {
	if (el.getAttribute(name) !== value) el.setAttribute(name, value)
}

function apply(root: HTMLElement) {
	const v = values.get(root)
	const target = root.querySelector<HTMLElement>(SELECT_FOCUS_SELECTOR)
	if (!v || !target || !v.labelledby) return
	setAttr(target, "role", "combobox")
	setAttr(target, "aria-haspopup", "listbox")
	setAttr(target, "aria-expanded", v.expanded === true ? "true" : "false")
	setAttr(target, "aria-labelledby", v.labelledby)
	if (v.describedby) setAttr(target, "aria-describedby", v.describedby)
	else if (target.hasAttribute("aria-describedby")) target.removeAttribute("aria-describedby")
}

/** RB-33: the non-empty ids joined into one IDREF list (aria-labelledby, aria-describedby), or undefined when none is left. */
export function idList(...ids: (string | null | undefined | false)[]): string | undefined {
	const kept = ids.filter((id): id is string => typeof id === "string" && id.trim() !== "")
	return kept.length ? kept.join(" ") : undefined
}

export const vSelectLabel: Directive<HTMLElement, SelectLabelValue> = {
	mounted(el, binding) {
		values.set(el, binding.value)
		apply(el)
		// naive swaps the selection's contents (a value picked, the filter typed): re-apply. Only children are
		// watched, so setting the attributes above never triggers the observer again.
		if (typeof MutationObserver !== "undefined") {
			const observer = new MutationObserver(() => apply(el))
			observer.observe(el, { childList: true, subtree: true })
			observers.set(el, observer)
		}
	},
	updated(el, binding) {
		values.set(el, binding.value)
		apply(el)
	},
	unmounted(el) {
		observers.get(el)?.disconnect()
		observers.delete(el)
		values.delete(el)
	}
}
