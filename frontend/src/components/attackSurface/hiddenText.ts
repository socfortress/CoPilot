/**
 * Untrusted text as children of a `<bdi>` (#1468): plain runs, and each invisible or direction-changing
 * character as a visible `⟨U+202E⟩` in the warning colour, so nothing a host sent can reorder or hide what it says.
 */
import type { VNodeArrayChildren } from "vue"
import { h } from "vue"
import { hiddenSegments } from "./attackSurface"

export const HIDDEN_CLASS = "text-warning rounded-sm bg-[rgba(var(--warning-color-rgb)/0.18)] px-0.5 font-mono text-[0.9em]"

export function hiddenChildren(text: string): VNodeArrayChildren {
	return hiddenSegments(text).map(segment =>
		segment.hidden
			? h(
					"span",
					{ class: HIDDEN_CLASS, title: "An invisible or direction-changing character", "data-testid": "attack-surface-hidden-char" },
					segment.text
				)
			: segment.text
	)
}
