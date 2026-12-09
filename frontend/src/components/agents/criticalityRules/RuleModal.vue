<template>
	<n-modal
		v-model:show="show"
		preset="card"
		segmented
		:title="words.title"
		:bordered="false"
		:closable="!saving"
		:mask-closable="false"
		:close-on-esc="false"
		:style="{ width: 'min(720px, calc(100vw - 32px))' }"
		data-testid="rule-modal"
	>
		<n-spin :show="loading || saving" content-class="min-h-24">
			<RuleReview v-if="reviewed" :old="rule" :rule="reviewed.change.rule" :review="reviewed.review" />
			<RuleForm v-else-if="action === 'edit'" v-model:draft="draft" :tag-options />
		</n-spin>

		<template #footer>
			<div class="flex items-center justify-between gap-2">
				<n-button
					v-if="reviewed && action === 'edit'"
					:disabled="saving"
					data-testid="rule-back"
					@click="back()"
				>
					Back
				</n-button>
				<n-button v-else :disabled="saving" data-testid="rule-cancel" @click="show = false">Cancel</n-button>

				<n-button
					v-if="action === 'edit' && !reviewed"
					type="primary"
					:loading
					:disabled="!wanted || hasProblems"
					data-testid="rule-next"
					@click="loadReview()"
				>
					Review
				</n-button>
				<n-button
					v-else
					:type="action === 'delete' ? 'error' : 'primary'"
					:loading="saving"
					:disabled="loading || !reviewed"
					data-testid="rule-apply"
					@click="apply()"
				>
					{{ words.button }}
				</n-button>
			</div>
		</template>
	</n-modal>
</template>

<script setup lang="ts">
// Adds, edits, switches or deletes a criticality rule (#1434), always after showing what that does to the
// agents. The backend does the counting, and refuses (409) when something changed since: the dialog then
// shows a new review, or closes when it was the rule itself.
import type { RuleAction } from "./rules"
import type { AssetContextOptions, AssetTag } from "@/types/agents"
import type { ApiError } from "@/types/common"
import type { CriticalityRule, RuleReview as Review, RuleChange } from "@/types/criticality-rules"
import axios from "axios"
import { NButton, NModal, NSpin, useMessage } from "naive-ui"
import { computed, onBeforeUnmount, ref, shallowRef, watch } from "vue"
import Api from "@/api"
import { getApiErrorMessage } from "@/utils"
import { agentsText } from "../bulkEdit/bulkEdit"
import RuleForm from "./RuleForm.vue"
import RuleReview from "./RuleReview.vue"
import { bodyFrom, draftFrom, draftProblems, tagChoices } from "./rules"

const { rule, action, automaticTags } = defineProps<{
	/** The rule to change; null to add one. */
	rule: CriticalityRule | null
	action: RuleAction
	/** Every automatic tag there is. */
	automaticTags: AssetTag[]
}>()

const emit = defineEmits<{
	(e: "changed"): void
}>()

const show = defineModel<boolean>("show", { default: false })

const message = useMessage()
const draft = ref(draftFrom(null))
const inUse = shallowRef<AssetContextOptions | null>(null)
/** The review on screen, with the change it answers: exactly that is made. */
const reviewed = shallowRef<{ change: RuleChange; review: Review } | null>(null)
const loading = shallowRef(false)
const saving = shallowRef(false)
let controller: AbortController | null = null

/** The rule as it would be; null to delete it, and while the form misses something. */
const wanted = computed(() => (action === "delete" ? null : bodyFrom(draft.value)))
const hasProblems = computed(() => Object.keys(draftProblems(draft.value)).length > 0)
const tagOptions = computed(() => tagChoices(automaticTags, inUse.value))

const words = computed(() => {
	const name = `“${rule?.name}”`
	const to = rule?.enabled ? "off" : "on"
	if (action === "switch")
		return { title: `Switch ${to} ${name}`, button: `Switch ${to}`, done: `Rule switched ${to}` }
	if (action === "delete") return { title: `Delete ${name}`, button: "Delete rule", done: "Rule deleted" }
	if (rule) return { title: `Edit ${name}`, button: "Save rule", done: "Rule saved" }
	return { title: "Add a criticality rule", button: "Add rule", done: "Rule added" }
})

async function loadReview() {
	controller?.abort()
	const current = new AbortController()
	controller = current
	const change = { rule_id: rule?.id ?? null, version: rule?.version ?? null, rule: wanted.value }
	loading.value = true
	try {
		const res = await Api.criticalityRules.preview(change, current.signal)
		reviewed.value = { change, review: res.data.review }
	} catch (err) {
		if (axios.isCancel(err)) return
		fail(err, "Couldn't review the change")
	} finally {
		if (controller === current) loading.value = false
	}
}

/** Back to the form; to the list when there's no form, or when someone else changed or deleted the rule. */
function fail(err: unknown, fallback: string) {
	const { response } = err as ApiError
	message.error(getApiErrorMessage(err as ApiError) || fallback, { duration: 10000 })
	reviewed.value = null
	if (action === "edit" && response?.status !== 404 && response?.status !== 409) return
	show.value = false
	emit("changed")
}

function back() {
	controller?.abort()
	reviewed.value = null
}

async function apply() {
	if (!reviewed.value) return
	saving.value = true
	try {
		const { change, review } = reviewed.value
		const { changed } = (await Api.criticalityRules.apply(change, review.review)).data
		message.success(`${words.value.done}${changed ? `: ${agentsText(changed)} changed level` : ""}`)
		show.value = false
		emit("changed")
	} catch (err) {
		if ((err as ApiError).response?.status !== 409) return fail(err, "Couldn't change the rule")
		message.error(getApiErrorMessage(err as ApiError), { duration: 10000 })
		await loadReview()
	} finally {
		saving.value = false
	}
}

watch(show, open => {
	controller?.abort()
	if (!open) return
	reviewed.value = null
	draft.value = draftFrom(rule)
	if (action !== "edit") {
		draft.value.enabled = !draft.value.enabled
		loadReview()
		return
	}
	// Only suggestions: without them, every tag is typed in.
	Api.agents
		.getAssetContextOptions()
		.then(res => {
			inUse.value = res.data
		})
		.catch(() => {})
})

onBeforeUnmount(() => controller?.abort())
</script>
