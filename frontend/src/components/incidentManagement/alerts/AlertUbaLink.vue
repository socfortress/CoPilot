<template>
	<CardKV v-if="ubaAlertId || contextOptions.length > 1">
		<template #key>user behavior</template>
		<template #value>
			<div class="flex flex-col gap-3">
				<label v-if="contextOptions.length > 1" class="flex flex-wrap items-center gap-2 text-xs">
					Linked source document
					<select v-model="contextId" class="bg-default border-default max-w-full rounded border p-1">
						<option v-for="item in contextOptions" :key="item.value" :value="item.value">
							{{ item.label }}
						</option>
					</select>
				</label>
				<a
					v-if="alertPage"
					:href="alertPage.href()"
					class="text-primary w-fit font-mono"
					data-testid="alert-uba-alert-link"
					@click="follow($event, alertPage)"
				>
					UBA alert
					<Icon :name="LinkIcon" :size="13" class="relative top-0.5" />
				</a>
				<a
					v-if="entityPage"
					:href="entityPage.href()"
					class="text-primary w-fit font-mono"
					data-testid="alert-uba-entity-link"
					@click="follow($event, entityPage)"
				>
					{{ entityName || entityKey }}
					<Icon :name="LinkIcon" :size="13" class="relative top-0.5" />
				</a>
				<span v-if="openingVerdict" data-testid="uba-opening-verdict">
					Opening verdict · {{ openingVerdict }}
				</span>
				<UbaOpeningScore
					v-if="score && ubaAlertId"
					:score
					:alert-id="ubaAlertId"
					:customer-code="alert.customer_code"
				/>
			</div>
		</template>
	</CardKV>
</template>

<script setup lang="ts">
// Links an incident alert raised by SOCFortress UBA to the pages of its UBA alert and entity. UBA puts
// its own alert id and entity in the alert document, which CoPilot keeps as the asset's alert context.
// Real links: a middle-click or "open in new tab" works, a plain click navigates in the app.
import type { EntityRoute } from "@/composables/useNavigation"
import type { Alert, AlertContextDetails } from "@/types/incidentManagement/alerts"
import type { UbaOpeningScore as OpeningScore } from "@/types/uba"
import { computed, ref, watch } from "vue"
import Api from "@/api"
import CardKV from "@/components/common/cards/CardKV.vue"
import Icon from "@/components/common/Icon.vue"
import UbaOpeningScore from "@/components/uba/UbaOpeningScore.vue"
import { useNavigation } from "@/composables/useNavigation"
import { ubaContextOptions, verdictLabel } from "./utils"

const { alert, feedbackRevision } = defineProps<{ alert: Alert; feedbackRevision?: number }>()
const selected = defineModel<number>("selectedContext")
const openingVerdict = ref("")

const LinkIcon = "carbon:launch"

const { routeUbaAlert, routeUbaEntity } = useNavigation()
const context = ref<AlertContextDetails | null>(null)
const score = ref<OpeningScore | null>(null)

function text(key: string) {
	const value = context.value?.[key]
	return typeof value === "string" && value ? value : undefined
}
const ubaAlertId = computed(() => text("uba_alert_id"))
const entityKey = computed(() => text("uba_entity_key"))
const entityName = computed(() => text("uba_entity_name"))

const alertPage = computed(() => (ubaAlertId.value ? routeUbaAlert(alert.customer_code, ubaAlertId.value) : null))
const entityPage = computed(() => (entityKey.value ? routeUbaEntity(alert.customer_code, entityKey.value) : null))

function follow(event: MouseEvent, page: EntityRoute | null) {
	// Leave a modified click (new tab / window) to the browser.
	if (!page || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
	event.preventDefault()
	page.navigate()
}

// A merged incident can have one source context per opening. Fetch only the selected one.
const contextOptions = computed(() => ubaContextOptions(alert))
const contextId = computed({
	get: () =>
		contextOptions.value.find(item => item.value === selected.value)?.value ?? contextOptions.value[0]?.value,
	set: value => (selected.value = value)
})

// GELF transports the snapshot as JSON text. Older source mappings can omit the field entirely.
function readScore(raw: unknown): OpeningScore | null {
	let score: Partial<OpeningScore> | null
	try {
		score = typeof raw === "string" ? JSON.parse(raw) : (raw as Partial<OpeningScore> | null)
	} catch {
		return null
	}
	return score &&
		Number.isFinite(score.prior_risk) &&
		Number.isFinite(score.added_points) &&
		Number.isFinite(score.opening_risk) &&
		typeof score.trigger_rule_id === "string" &&
		Array.isArray(score.top_contributors) &&
		score.top_contributors.every(
			c =>
				c &&
				typeof c.rule_id === "string" &&
				Number.isFinite(c.points) &&
				Array.isArray(c.evidence) &&
				c.evidence.every(id => typeof id === "string")
		)
		? (score as OpeningScore)
		: null
}

watch(
	[() => alert.customer_code, () => alert.id, contextId, () => feedbackRevision],
	async ([customer, , id], _, onCleanup) => {
		context.value = null
		score.value = null
		openingVerdict.value = ""
		if (id == null) return
		const controller = new AbortController()
		onCleanup(() => controller.abort())
		try {
			const { data } = await Api.incidentManagement.alerts.getAlertContext(id, controller.signal)
			if (controller.signal.aborted || !data.success) return
			context.value = data.alert_context?.context ?? null
			const openingId = ubaAlertId.value
			if (!openingId) return
			score.value = readScore(context.value?.uba_opening_score)
			const response = await Api.uba.getAlert(customer, openingId, controller.signal)
			const detail = response.data.alert
			if (
				!controller.signal.aborted &&
				detail?.id === openingId &&
				detail.tenant_id === customer &&
				(detail.copilot_alert_id == null || detail.copilot_alert_id === alert.id)
			) {
				score.value ??= readScore(detail.opening_score)
				openingVerdict.value =
					detail.verdict === "FALSE_POSITIVE" || detail.verdict === "TRUE_POSITIVE"
						? verdictLabel(detail.verdict)
						: (detail.verdict ?? verdictLabel(null))
			}
		} catch {
			// Keep the incident and its UBA links usable when a source context or UBA itself is unavailable.
		}
	},
	{ immediate: true }
)
</script>
