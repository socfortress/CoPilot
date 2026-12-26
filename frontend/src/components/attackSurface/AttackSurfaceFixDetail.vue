<template>
	<div
		class="border-default bg-secondary/30 grid gap-x-8 gap-y-5 border-t px-4 py-4 lg:grid-cols-2"
		data-testid="attack-surface-fix-detail"
	>
		<div class="flex min-w-0 flex-col gap-5">
			<section class="flex flex-col gap-1.5">
				<span :class="SECTION_LABEL">Why {{ fix.priority }}</span>
				<ul class="m-0 flex list-none flex-col gap-1 p-0" data-testid="attack-surface-fix-reasons">
					<li v-for="(reason, index) of reasons(fix)" :key="index" class="text-default text-sm break-words">
						<AttackSurfaceSegments :segments="reason" />
					</li>
				</ul>
			</section>
			<section v-if="fix.remediation" class="flex flex-col gap-1.5">
				<span :class="SECTION_LABEL">What to do</span>
				<p class="text-default m-0 text-sm">{{ fix.remediation }}</p>
			</section>
			<section
				v-if="fix.software?.listed.length && fix.agents.length"
				class="flex flex-col gap-1.5"
				data-testid="attack-surface-fix-vulnerabilities"
			>
				<span :class="SECTION_LABEL">{{ LISTED_LABELS[fix.software.listed_by] }}</span>
				<ul
					class="divide-border border-default bg-default m-0 flex list-none flex-col divide-y rounded-lg border p-0"
				>
					<AttackSurfaceVulnerabilityRow
						v-for="one of fix.software.listed"
						:key="one.cve"
						:one
						:on="fix.agents[0].agent"
						:customer-code="fix.customer_code"
					/>
				</ul>
				<span v-if="restText(fix.software)" class="text-tertiary text-xs">{{ restText(fix.software) }}</span>
			</section>
		</div>
		<div class="flex min-w-0 flex-col gap-5">
			<section class="flex flex-col gap-1.5" data-testid="attack-surface-fix-places">
				<span :class="SECTION_LABEL">Where</span>
				<div v-for="(group, index) of byEvidence(places)" :key="index" class="flex flex-col gap-1.5">
					<ul class="m-0 flex list-none flex-col gap-1 p-0">
						<li
							v-for="place of group.places"
							:key="place.service_id"
							class="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs"
						>
							<button
								:id="placeId(fix, place.service_id)"
								type="button"
								class="text-primary min-w-0 text-left font-mono text-sm break-all hover:underline"
								:data-testid="`attack-surface-fix-place-${place.service_id}`"
								@click="emit('open-service', place.service_id)"
							>
								<AttackSurfaceText :text="place.asset.value" />
								{{ portText(place) }}
							</button>
							<n-tag
								v-if="place.triage_status !== 'untriaged'"
								:type="TRIAGE_TAGS[place.triage_status]"
								size="tiny"
								round
								:bordered="false"
							>
								{{ triageLabel(place.triage_status) }}
							</n-tag>
							<span v-if="place.triage_assignee" class="text-secondary min-w-0 break-all">
								<AttackSurfaceText :text="place.triage_assignee" />
							</span>
							<span
								v-if="place.opened_at"
								class="text-tertiary"
								:title="dateText(place.opened_at, dFormats.datetime)"
							>
								opened {{ dayjs(place.opened_at).fromNow() }}
							</span>
						</li>
					</ul>
					<AttackSurfaceEvidence v-if="group.evidence" :evidence="group.evidence" />
				</div>
				<div v-if="fix.places_total > FIRST_PLACES" class="flex flex-wrap items-center gap-x-3 gap-y-1">
					<n-button
						v-if="fix.places.length > FIRST_PLACES"
						text
						size="small"
						type="primary"
						data-testid="attack-surface-fix-places-more"
						@click="everywhere = !everywhere"
					>
						{{ everywhere ? "Show fewer" : `Show ${fix.places.length - FIRST_PLACES} more` }}
					</n-button>
					<span class="text-tertiary text-xs">
						{{ places.length }} of {{ fix.places_total.toLocaleString() }} open ports
					</span>
				</div>
			</section>
			<section v-if="fix.agents.length" class="flex flex-col gap-1.5">
				<span :class="SECTION_LABEL">{{ fix.agents_total === 1 ? "Server" : "Servers" }}</span>
				<AttackSurfaceAgentNames
					class="text-sm"
					:matches="fix.agents"
					:room="fix.agents.length"
					:total="fix.agents_total"
					linked
				/>
			</section>
		</div>
	</div>
</template>

<script setup lang="ts">
// Why something to fix is as urgent as it is (#1468), what to do about it, and where it is.
import type { AttackSurfaceFix } from "@/types/attack-surface"
import { NButton, NTag } from "naive-ui"
import { computed, ref } from "vue"
import { SECTION_LABEL } from "@/components/common/section-label"
import { useSettingsStore } from "@/stores/settings"
import dayjs from "@/utils/dayjs"
import { portText, TRIAGE_TAGS, triageLabel } from "./attackSurface"
import AttackSurfaceAgentNames from "./AttackSurfaceAgentNames.vue"
import AttackSurfaceEvidence from "./AttackSurfaceEvidence.vue"
import AttackSurfaceSegments from "./AttackSurfaceSegments.vue"
import AttackSurfaceText from "./AttackSurfaceText.vue"
import AttackSurfaceVulnerabilityRow from "./AttackSurfaceVulnerabilityRow.vue"
import { byEvidence, LISTED_LABELS, placeId, reasons, restText } from "./fixes"
import { dateText } from "./format"

const { fix } = defineProps<{ fix: AttackSurfaceFix }>()
const emit = defineEmits<{ (e: "open-service", serviceId: number): void }>()

/** How many of its ports show at first. */
const FIRST_PLACES = 10

const dFormats = useSettingsStore().dateFormat

const everywhere = ref(false)
const places = computed(() => (everywhere.value ? fix.places : fix.places.slice(0, FIRST_PLACES)))
</script>
