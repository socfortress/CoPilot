<template>
	<n-modal
		:show
		preset="card"
		:title
		class="max-w-xl"
		:mask-closable="!saving"
		:closable="!saving"
		data-testid="automation-promote-dialog"
		@update:show="value => !value && emit('cancel')"
	>
		<div v-if="gate && kind" class="flex flex-col gap-4">
			<template v-if="kind === 'earned'">
				<p class="text-sm" data-testid="automation-promote-evidence">
					{{ agreementText(gate) }}: the lower bound {{ formatBound(gate.lower_bound) }} meets level
					{{ gate.level }}'s floor of {{ formatBound(gate.floor) }}.
				</p>
				<p class="text-secondary text-xs">
					Level {{ gate.level }}'s actions then run on the alert's own host without a person approving each
					one. CoPilot moves the level back to propose by itself if agreement falls under the floor, if
					{{ marksPhrase }} marked “should not have run” within 30 days, or if the investigation model
					changes. Your name and the numbers go in CoPilot's audit.
				</p>
			</template>
			<template v-else>
				<n-alert type="warning" :bordered="false" title="No evidence yet">
					<div class="flex flex-col gap-2 text-sm">
						<p v-if="hasText" class="whitespace-pre-line" data-testid="automation-promote-text">
							{{ acknowledgementText }}
						</p>
						<p v-else data-testid="automation-promote-text-missing">
							CoPilot sent no acknowledgement text, so this can't be acknowledged. Reload the policy and
							try again.
						</p>
						<p class="text-xs">
							{{ agreementText(gate) }} (lower bound {{ formatBound(gate.lower_bound) }}, floor
							{{ formatBound(gate.floor) }}). Your name, the time and this acknowledgement go in CoPilot's
							audit, and the level shows as turned on without evidence.
						</p>
					</div>
				</n-alert>
				<n-checkbox
					v-model:checked="acknowledged"
					:disabled="saving || !hasText"
					data-testid="automation-promote-ack"
				>
					I turn auto on for level {{ gate.level }} for {{ customerCode }} without evidence.
				</n-checkbox>
			</template>
			<div class="flex justify-end gap-2">
				<n-button
					size="small"
					:disabled="saving"
					data-testid="automation-promote-cancel"
					@click="emit('cancel')"
				>
					Cancel
				</n-button>
				<n-button
					size="small"
					:type="kind === 'earned' ? 'primary' : 'warning'"
					:disabled="!ready"
					:loading="saving"
					data-testid="automation-promote-confirm"
					@click="ready && emit('confirm')"
				>
					{{ kind === "earned" ? "Turn on auto" : "Acknowledge and turn on auto" }}
				</n-button>
			</div>
		</div>
	</n-modal>
</template>

<script setup lang="ts">
// The confirm before turning auto on for a level 2–4 (talon-analyst plan AP-2b, SPEC D104): on
// evidence, a plain confirm with the numbers; without it, CoPilot's acknowledgement text and a box
// to tick, after which the parent sends `acknowledge_no_evidence: true`.
import type { TalonAutomationLevelGate } from "@/api/endpoints/talonAutomation"
import { NAlert, NButton, NCheckbox, NModal } from "naive-ui"
import { computed, ref, watch } from "vue"
import { agreementText, formatBound } from "./gate"

const props = defineProps<{
	show: boolean
	customerCode: string
	gate: TalonAutomationLevelGate | null
	kind: "earned" | "override" | null
	/** CoPilot's `no_evidence_acknowledgement_text`, shown as it sent it. */
	acknowledgementText: string
	saving?: boolean
}>()

const emit = defineEmits<{
	(e: "confirm"): void
	(e: "cancel"): void
}>()

const acknowledged = ref(false)
// Every opening asks again.
watch(
	() => props.show,
	() => {
		acknowledged.value = false
	}
)

const hasText = computed(() => props.acknowledgementText.trim().length > 0)
const marksPhrase = computed(() => {
	const marks = props.gate?.marks_to_demote ?? 1
	return marks === 1 ? "one run is" : `${marks} runs are`
})
const ready = computed(
	() =>
		!props.saving && (props.kind === "earned" || (props.kind === "override" && hasText.value && acknowledged.value))
)
const title = computed(() =>
	props.gate
		? `Turn on auto for level ${props.gate.level} for ${props.customerCode}${props.kind === "override" ? " without evidence" : ""}`
		: "Turn on auto"
)
</script>
