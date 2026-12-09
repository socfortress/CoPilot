// Every select in the builder (SOAR_BUILDER_DESIGN.md section 9, rule 4): a menu as wide as its options
// need (at least 360px, never the trigger's width), options that wrap rather than being cut off, and no
// virtual scroll (a virtual list measures rows at one height, which wrapped options break). The menu is
// teleported out of the builder, so it carries `rb-scope` for the tokens and `rb-wide-menu` for the
// overrides in tokens.scss. RB-32: the trigger carries `rb-wrap-trigger` too, so every builder select's
// chosen value wraps in its trigger over more lines (tokens.scss), never cut with naive-ui's ellipsis.
// RB-31: `bdiLabel` renders an untrusted option label (a saved playbook's name) as text in its own <bdi>, every hidden
// character marked (visibleText), whole: a bidi override or a zero-width character can't make it read as another.
import type { VNode } from "vue"
import { h } from "vue"
import { visibleText } from "./untrustedText"

export const WIDE_SELECT = {
	consistentMenuWidth: false,
	virtualScroll: false,
	class: "rb-wrap-trigger",
	menuProps: { class: "rb-scope rb-wide-menu" }
} as const

/** RB-31: an option's (and the chosen value's) label as marked text inside a <bdi>, never cut, never markup. */
export function bdiLabel(option: { label?: unknown }): VNode {
	return h("bdi", null, typeof option.label === "string" ? visibleText(option.label) : "")
}
