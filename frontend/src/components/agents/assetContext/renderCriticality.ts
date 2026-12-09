import type { SelectOption } from "naive-ui"
import type { AssetCriticality } from "@/types/agents"
import { h } from "vue"
import { NOT_SET } from "./criticality"
import CriticalityTag from "./CriticalityTag.vue"

/** A select's `render-label` for `CRITICALITY_FILTER_OPTIONS`: each level as its dot and word. */
export function renderCriticality(option: SelectOption) {
	return h(CriticalityTag, { criticality: option.value === NOT_SET ? null : (option.value as AssetCriticality) })
}
