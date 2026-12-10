<script lang="ts">
// Long identifiers (action names, artifacts, datapaths, hashes, URLs) wrap at their natural break
// points: the text is split after . _ - / : and backslash, with a <wbr> between segments. Every
// segment is a text node made by the render function, so untrusted text never becomes markup, and
// whitespace is never condensed by the template compiler. Hidden characters (bidi, zero-width,
// controls) are shown as ⟨U+XXXX⟩ markers first (untrustedText.ts). With `marks` (search tokens), the
// matching pieces are wrapped in <mark>, still as text nodes.
import type { PropType, VNode } from "vue"
import { defineComponent, h } from "vue"
import { breakable, BREAKABLE_MAX, highlightSegments } from "./blockView"
import { visibleText } from "./untrustedText"

function withBreaks(text: string): (VNode | string)[] {
	return text.length > BREAKABLE_MAX ? [text] : breakable(text).flatMap((seg, i) => (i ? [h("wbr"), seg] : [seg]))
}

export default defineComponent({
	name: "Breakable",
	props: {
		text: { type: [String, Number], default: "" },
		mono: Boolean,
		marks: { type: Array as PropType<string[]>, default: null }
	},
	setup(props) {
		return () => {
			const s = visibleText(props.text)
			const children: (VNode | string)[] = []
			if (props.marks && props.marks.length) {
				for (const piece of highlightSegments(s, props.marks)) {
					const inner = withBreaks(piece.text)
					if (piece.mark) children.push(h("mark", { class: "rb-mark" }, inner))
					else children.push(...inner)
				}
			} else {
				children.push(...withBreaks(s))
			}
			return h("span", { class: ["rb-brk", { mono: props.mono }] }, children)
		}
	}
})
</script>

<style scoped>
.rb-brk {
	min-width: 0;
	overflow-wrap: anywhere;
}
.rb-brk.mono {
	font-family: var(--rb-mono);
}
.rb-mark {
	background: color-mix(in srgb, var(--warning-color) 28%, transparent);
	color: inherit;
	border-radius: 2px;
}
</style>
