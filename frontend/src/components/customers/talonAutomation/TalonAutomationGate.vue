<template>
	<div
		class="border-default flex flex-col gap-2 rounded-md border px-3 py-2"
		:data-testid="`automation-gate-${gate.level}`"
	>
		<div class="flex flex-wrap items-center gap-2">
			<span class="text-sm font-semibold">Agreement gate</span>
			<n-tag
				size="small"
				:type="stateText.type"
				:bordered="false"
				:data-testid="`automation-gate-${gate.level}-state`"
			>
				{{ stateText.label }}
			</n-tag>
			<n-tag
				v-if="gate.effective_mode !== gate.target_mode"
				size="small"
				:bordered="false"
				:data-testid="`automation-gate-${gate.level}-effective`"
			>
				Runs as {{ MODE_TEXT[gate.effective_mode].label.toLowerCase() }}
			</n-tag>
		</div>
		<p class="text-secondary text-xs">{{ stateText.detail }}</p>

		<p v-if="gate.state === 'demoted'" class="text-sm" :data-testid="`automation-gate-${gate.level}-demotion`">
			{{ demotionText }}
		</p>
		<p v-if="gate.state === 'override'" class="text-sm" :data-testid="`automation-gate-${gate.level}-overridden`">
			{{ overrideText }}
		</p>

		<div class="text-sm" :data-testid="`automation-gate-${gate.level}-evidence`">
			{{ agreementText(gate) }} · lower bound {{ formatBound(gate.lower_bound) }} · floor
			{{ formatBound(gate.floor) }}
		</div>
		<p v-if="needed" class="text-secondary text-xs" :data-testid="`automation-gate-${gate.level}-needed`">
			{{ needed }}
		</p>
		<p class="text-secondary text-xs" :data-testid="`automation-gate-${gate.level}-marks`">
			{{ marksText(gate) }}
		</p>
		<p class="text-secondary text-xs" :data-testid="`automation-gate-${gate.level}-window`">
			Decisions on this level's actions in the last 90 days count, {{ modelText }}.
		</p>

		<div v-if="kind" class="flex flex-wrap items-center gap-2">
			<!-- Without evidence is the plain button: the confirm, not this, carries the warning. -->
			<n-button
				size="small"
				:type="kind === 'earned' ? 'primary' : 'default'"
				:disabled="!!blockedReason || busy"
				:data-testid="`automation-gate-${gate.level}-${kind === 'earned' ? 'promote' : 'override'}`"
				@click="emit('promote', kind)"
			>
				{{ kind === "earned" ? "Turn on auto" : "Turn on auto without evidence…" }}
			</n-button>
			<span
				v-if="blockedReason"
				class="text-secondary text-xs"
				:data-testid="`automation-gate-${gate.level}-blocked`"
			>
				{{ blockedReason }}
			</span>
		</div>
	</div>
</template>

<script setup lang="ts">
// One level 2–4's agreement gate (talon-analyst plan AP-2b frontend, SPEC D104): the admin's choice
// and what CoPilot enforces, the state, "k of n agreed, lower bound x, floor y", what earning still
// needs, the marks, the last demotion or the override; and "Turn on auto" when earned, "Turn on auto
// without evidence…" when not. The parent confirms and sends the promotion.
import type { TalonAutomationLevelGate } from "@/api/endpoints/talonAutomation"
import { NButton, NTag } from "naive-ui"
import { computed } from "vue"
import { parseUtc } from "@/components/talonChat/v2/approvals"
import { useSettingsStore } from "@/stores/settings"
import { formatDate } from "@/utils/format"
import { MODE_TEXT } from "./automation"
import {
	agreementText,
	DEMOTION_CODE_TEXT,
	formatBound,
	GATE_STATE_TEXT,
	marksText,
	neededText,
	promotion
} from "./gate"

const props = defineProps<{
	gate: TalonAutomationLevelGate
	/** The investigation model the evidence counts on (`automation_model`). */
	model: string | null
	/** Why turning auto on isn't offered now (unsaved changes, no service user); null when it is. */
	blockedReason?: string | null
	busy?: boolean
}>()

const emit = defineEmits<{
	(e: "promote", kind: "earned" | "override"): void
}>()

const dFormats = useSettingsStore().dateFormat

const stateText = computed(() => GATE_STATE_TEXT[props.gate.state] ?? GATE_STATE_TEXT.not_auto)
const kind = computed(() => promotion(props.gate))
const needed = computed(() => neededText(props.gate))
const modelText = computed(() =>
	props.model
		? `on the investigation model ${props.model}`
		: "from runs that named no investigation model (Talon hasn't named one yet)"
)

function when(value: string | null): string | null {
	const date = parseUtc(value)
	return date ? `on ${formatDate(date, dFormats.datetime)}` : null
}

/** "Demoted on <when>: <CoPilot's reason>" (the code's words when there is no reason). */
const demotionText = computed(() => {
	const code = props.gate.demoted_code
	const why = props.gate.demoted_reason || (code ? (DEMOTION_CODE_TEXT[code] ?? code) : null)
	const at = when(props.gate.demoted_at)
	return ["Demoted", at].filter(Boolean).join(" ") + (why ? `: ${why}` : "")
})
/** "Turned on without evidence by <admin> on <when>". */
const overrideText = computed(() =>
	[
		"Turned on without evidence",
		props.gate.override_by_username ? `by ${props.gate.override_by_username}` : null,
		when(props.gate.override_at)
	]
		.filter(Boolean)
		.join(" ")
)
</script>
