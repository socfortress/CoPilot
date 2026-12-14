import type { FileDiff, PacksOverview, SyncCheck, SyncStatus } from "@/types/wazuh-rule-packs"
import { HttpClient } from "../http-client"

// The SOCFortress Wazuh rule packs (#1447), for admins. Nothing here changes the Wazuh manager.

const base = "/wazuh_rule_packs"

export default {
	status(signal?: AbortSignal) {
		return HttpClient.get<SyncStatus>(`${base}/status`, { signal })
	},
	/** Every pack against the manager; refresh reads the manager again instead of the last minute's read. */
	packs(refresh = false, signal?: AbortSignal) {
		return HttpClient.get<PacksOverview>(`${base}/packs`, { params: { refresh }, signal })
	},
	/** Check for a newer release now; 409 while one is under way. */
	checkNow() {
		return HttpClient.post<SyncCheck>(`${base}/sync`)
	},
	/** A release's bundle.json, for a CoPilot that can't reach GitHub. */
	upload(file: File) {
		const form = new FormData()
		form.append("file", file)
		return HttpClient.post<SyncCheck>(`${base}/bundle`, form)
	},
	setIgnored(packId: string, ignored: boolean) {
		const url = `${base}/packs/${encodeURIComponent(packId)}/ignore`
		return ignored ? HttpClient.post(url) : HttpClient.delete(url)
	},
	fileDiff(packId: string, fileName: string, signal?: AbortSignal) {
		return HttpClient.get<FileDiff>(
			`${base}/packs/${encodeURIComponent(packId)}/files/${encodeURIComponent(fileName)}/diff`,
			{
				signal
			}
		)
	}
}
