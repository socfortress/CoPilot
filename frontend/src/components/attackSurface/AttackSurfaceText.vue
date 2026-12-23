<script lang="ts">
// One value a scanned host or a person wrote, as text inside <bdi>: its direction can't reorder what is around
// it, and its invisible or direction-changing characters show as ⟨U+202E⟩ (`hiddenText.ts`). Never markup.
import type { PropType } from "vue"
import { defineComponent, h } from "vue"
import { hiddenChildren } from "./hiddenText"

export default defineComponent({
	name: "AttackSurfaceText",
	props: {
		text: { type: String as PropType<string | null | undefined>, default: "" }
	},
	setup(props) {
		return () => h("bdi", { class: "attack-surface-text", style: { unicodeBidi: "isolate" } }, hiddenChildren(props.text ?? ""))
	}
})
</script>
