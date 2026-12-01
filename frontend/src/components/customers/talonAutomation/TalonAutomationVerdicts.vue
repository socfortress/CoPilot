<template>
	<n-card size="small" title="Verdict context" data-testid="automation-verdicts">
		<div class="flex flex-col gap-3">
			<p class="text-secondary text-sm">
				Talon's severity against people's verdicts on this customer's alerts, beside the gate's score. Context
				only: it never earns or demotes a level, which only decisions on the levels' actions do.
			</p>

			<n-spin :show="loading" size="small">
				<n-alert
					v-if="failure"
					type="warning"
					:bordered="false"
					size="small"
					data-testid="automation-verdicts-error"
				>
					{{ failure.detail }}
				</n-alert>
				<div v-else-if="data" class="flex flex-col gap-3">
					<p class="text-base font-semibold" data-testid="automation-verdicts-agreement">
						{{ verdictAgreementText(data) }}
					</p>
					<p class="text-secondary text-xs">
						The last {{ data.days }} days, the newest report per alert. Agreeing, in bold: a true positive
						Talon rated High or Critical, or a false positive it rated Low or Informational. Medium counts
						neither way.
					</p>
					<div class="overflow-x-auto">
						<n-table size="small" :bordered="false" data-testid="automation-verdicts-table">
							<thead>
								<tr>
									<th>People's verdict</th>
									<th v-for="severity of VERDICT_SEVERITIES" :key="severity" class="text-right!">
										{{ severity }}
									</th>
								</tr>
							</thead>
							<tbody>
								<tr v-for="row of rows" :key="row.key" :data-testid="`automation-verdicts-${row.key}`">
									<td>{{ row.label }}</td>
									<td
										v-for="severity of VERDICT_SEVERITIES"
										:key="severity"
										class="text-right font-mono"
										:class="{
											'font-semibold': agrees(row.key, severity),
											'text-secondary': NEUTRAL.includes(severity)
										}"
									>
										{{ row.counts[severity] }}
									</td>
								</tr>
							</tbody>
						</n-table>
					</div>
					<p class="text-secondary text-xs" data-testid="automation-verdicts-left-out">
						{{ verdictLeftOutText(data) }} A report that suspected testing still rates the activity as if it
						were real, so a simulation closed as expected activity isn't held against it.
					</p>
					<n-alert
						v-if="data.verdicts === 'missing' || data.verdicts === 'denied'"
						type="warning"
						:bordered="false"
						size="small"
						data-testid="automation-verdicts-unreadable"
					>
						Talon can't read CoPilot's alert verdicts (the column is
						{{ data.verdicts === "missing" ? "missing" : "not granted to its read-only user" }}), so every
						alert reads as without a verdict.
					</n-alert>
					<p v-if="data.capped" class="text-secondary text-xs" data-testid="automation-verdicts-capped">
						Only the newest investigations were counted: there were more than Talon counts in one answer.
					</p>
				</div>
				<div v-else class="min-h-8" />
			</n-spin>
		</div>
	</n-card>
</template>

<script setup lang="ts">
// The verdict context beside the agreement gate's score (talon-analyst plan AP-2b, SPEC D104 b; CoPilot's
// `GET /api/talon/v2/automation/{customer_code}/verdicts`, counted by talon-analyst's FR-API-47 because a
// report's `testing_suspected` never reaches CoPilot): Talon's severity against people's true and false
// positive verdicts, testing-suspected reports left out. What agrees is CoPilot's rule (`agreed`,
// `compared`, `neutral`), shown with the counts so it can be checked. Context only.
import type { TalonAutomationVerdicts, TalonVerdictSeverity } from "@/api/endpoints/talonAutomation"
import type { TalonFailure } from "@/api/endpoints/talonUsage"
import { NAlert, NCard, NSpin, NTable } from "naive-ui"
import { computed, onBeforeUnmount, ref, watch } from "vue"
import Api from "@/api"
import { VERDICT_SEVERITIES } from "@/api/endpoints/talonAutomation"
import { talonFailure } from "@/api/endpoints/talonUsage"
import { verdictAgreementText, verdictLeftOutText } from "./gate"

const { customerCode } = defineProps<{ customerCode: string }>()

/** The severities that agree with each verdict (CoPilot's `AGREEING`), set in bold. */
const AGREEING: Record<"true_positive" | "false_positive", readonly TalonVerdictSeverity[]> = {
	true_positive: ["Critical", "High"],
	false_positive: ["Low", "Informational"]
}

/** The severities that count neither way, whatever the verdict (CoPilot's `NEUTRAL`), muted. */
const NEUTRAL: readonly TalonVerdictSeverity[] = ["Medium"]

const loading = ref(false)
const failure = ref<TalonFailure | null>(null)
const data = ref<TalonAutomationVerdicts | null>(null)

const rows = computed(() =>
	data.value
		? [
				{ key: "true_positive" as const, label: "True positive", counts: data.value.true_positive },
				{ key: "false_positive" as const, label: "False positive", counts: data.value.false_positive }
			]
		: []
)

function agrees(key: "true_positive" | "false_positive", severity: TalonVerdictSeverity): boolean {
	return AGREEING[key].includes(severity)
}

let controller: AbortController | null = null

async function load() {
	controller?.abort()
	controller = new AbortController()
	const signal = controller.signal
	loading.value = true
	failure.value = null
	try {
		data.value = (await Api.talonAutomation.getVerdicts(customerCode, signal)).data
	} catch (err) {
		if (signal.aborted) return
		data.value = null
		failure.value = talonFailure(err)
	} finally {
		if (!signal.aborted) loading.value = false
	}
}

watch(
	() => customerCode,
	() => load(),
	{ immediate: true }
)
onBeforeUnmount(() => controller?.abort())

defineExpose({ load })
</script>
