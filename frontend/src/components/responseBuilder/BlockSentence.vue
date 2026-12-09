<script lang="ts">
// DE-7: a logic block's sentence (blockSentence.ts), rendered as text nodes by a render function, so the spacing the
// words carry is kept exactly and no operand ever becomes markup. Words are plain text; each operand (untrusted: a run
// input, a block output, a typed value) sits whole in its own <bdi>, broken at its natural points; an operator the
// builder has no label for is its raw key in <code>. A long sentence collapses behind a visible "Show all" toggle,
// with every character still in the DOM; nothing is cut.
import type { PropType, VNode } from "vue"
import type { BlockSentence } from "./blockSentence"
import { defineComponent, h, ref } from "vue"
import { collapseLabel, needsCollapse } from "./blockView"
import Breakable from "./Breakable.vue"
import { visibleText } from "./untrustedText"

export default defineComponent({
	name: "BlockSentence",
	props: {
		sentence: { type: Object as PropType<BlockSentence>, required: true },
		/** The font only: 12px on a card, 13px in the Configure header, 11px in a timeline or log row. */
		size: { type: String as PropType<"card" | "panel" | "row">, default: "card" }
	},
	setup(props) {
		const open = ref(false)
		function stop(e: Event) {
			e.stopPropagation()
		}
		function onKey(e: KeyboardEvent) {
			// a timeline or log row selects on Enter / Space: the toggle's own key press must not reach it
			if (e.key === "Enter" || e.key === " ") e.stopPropagation()
		}
		return () => {
			const s = props.sentence
			const long = needsCollapse(s.text)
			const kids: (VNode | string)[] = s.parts.map(p => {
				if (p.kind === "word") return visibleText(p.text)
				if (p.kind === "operand") {
					return h("bdi", { class: ["rb-sent-op", `rb-sent-op--${p.source}`] }, [h(Breakable, { text: p.text, mono: p.mono })])
				}
				return h("code", { class: "rb-sent-code" }, [h("bdi", null, visibleText(p.text))])
			})
			const children: VNode[] = [h("span", { class: ["rb-sent-body", { "rb-sent--collapsed": long && !open.value }] }, kids)]
			if (long) {
				children.push(
					h(
						"button",
						{
							"type": "button",
							"class": "rb-sent-more nodrag nopan nokey",
							"aria-expanded": open.value ? "true" : "false",
							"onClick": (e: MouseEvent) => {
								e.stopPropagation()
								open.value = !open.value
							},
							"onDblclick": stop,
							"onKeydown": onKey
						},
						open.value ? "Show less" : collapseLabel(s.text)
					)
				)
			}
			return h("span", { "class": ["rb-sent", `rb-sent--${props.size}`], "data-test": "block-sentence" }, children)
		}
	}
})
</script>

<style scoped>
.rb-sent {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	min-width: 0;
	line-height: 1.45;
	color: var(--rb-fg);
}
.rb-sent--card {
	font-size: 12px;
}
.rb-sent--panel {
	font-size: 13px;
}
.rb-sent--row {
	font-size: 11px;
}
.rb-sent-body {
	display: block;
	min-width: 0;
	max-width: 100%;
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.rb-sent--collapsed {
	max-height: calc(4 * 1.45em); /* rb-clamp: show-more */
	overflow: hidden; /* rb-clamp: show-more */
	mask-image: linear-gradient(to bottom, #000 70%, transparent);
}
.rb-sent-op {
	min-width: 0;
	padding: 0 3px;
	border-radius: 4px;
	font-weight: 600;
	background: var(--rb-sunken);
	overflow-wrap: anywhere;
}
/* a run input reads apart from a field name: its own outline, not only the mono font */
.rb-sent-op--entity {
	background: color-mix(in srgb, var(--primary-color) var(--rb-tint), transparent);
	box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--primary-color) 35%, transparent);
}
.rb-sent-op--unset,
.rb-sent-op--missing {
	font-weight: 600;
	color: var(--rb-ink-warning);
	background: color-mix(in srgb, var(--warning-color) var(--rb-tint), transparent);
}
.rb-sent-code {
	padding: 0 3px;
	border-radius: 4px;
	font-family: var(--rb-mono);
	color: var(--rb-fg-2);
	background: var(--rb-sunken);
	overflow-wrap: anywhere;
}
.rb-sent-more {
	margin-top: 2px;
	padding: 0;
	border: none;
	background: transparent;
	cursor: pointer;
	font-family: var(--font-family);
	font-size: 11px;
	font-weight: 600;
	color: var(--rb-ink-primary);
}
.rb-sent-more:hover {
	text-decoration: underline;
}
.rb-sent-more:focus-visible {
	outline: 2px solid var(--primary-color);
	outline-offset: 2px;
	border-radius: 3px;
}
</style>
