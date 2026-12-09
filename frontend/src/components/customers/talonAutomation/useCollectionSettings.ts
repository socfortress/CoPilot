import type { TalonCollectionSettings } from "@/api/endpoints/talonAutomation"
import { onBeforeUnmount, ref } from "vue"
import Api from "@/api"

/**
 * The Talon collection setting (`GET /talon/v2/settings/collections`, admin only, whatever "Talon v2"
 * says) for level 2's card: the deployment's approvals and their pin state. One read for the artifacts
 * and the files, since CoPilot asks Velociraptor for every approved definition to answer it. After a
 * failed read there are no settings (`failed`), so the card shows no pin state, never a wrong one.
 */
export function useCollectionSettings() {
	const settings = ref<TalonCollectionSettings | null>(null)
	const failed = ref(false)
	let controller: AbortController | null = null

	async function load() {
		controller?.abort()
		controller = new AbortController()
		const signal = controller.signal
		try {
			const res = await Api.talonAutomation.getCollectionSettings(signal)
			if (signal.aborted) return
			settings.value = res.data
			failed.value = false
		} catch {
			if (signal.aborted) return
			settings.value = null
			failed.value = true
		}
	}

	onBeforeUnmount(() => controller?.abort())

	return { settings, failed, load }
}
