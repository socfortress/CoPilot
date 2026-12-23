<script lang="ts">
// A sentence of CoPilot's words and of text a scanned host or a person wrote. Rendered without a template,
// so no whitespace slips between the pieces, and each untrusted piece sits in its own <bdi>, as text, its
// invisible or direction-changing characters shown (`hiddenText.ts`).
import type { PropType } from "vue"
import type { Segment } from "./attackSurface"
import { defineComponent, h } from "vue"
import { hiddenChildren } from "./hiddenText"

export default defineComponent({
	name: "AttackSurfaceSegments",
	props: {
		segments: { type: Array as PropType<Segment[]>, required: true }
	},
	setup(props) {
		return () =>
			h(
				"span",
				{ class: "attack-surface-segments" },
				props.segments.map(segment =>
					segment.untrusted
						? h("bdi", { class: "font-medium", style: { unicodeBidi: "isolate" } }, hiddenChildren(segment.text))
						: segment.text
				)
			)
	}
})
</script>
