import { onBeforeUnmount } from "vue"

/**
 * One request at a time for a list: a new load aborts the one still in flight, and leaving the page aborts
 * the last. `run` answers undefined for a load another one superseded; `busy` says whether one is in flight.
 */
export function useLatest() {
	let current: AbortController | null = null

	async function run<T>(load: (signal: AbortSignal) => Promise<T>): Promise<T | undefined> {
		current?.abort()
		const own = new AbortController()
		current = own
		try {
			const result = await load(own.signal)
			return own.signal.aborted ? undefined : result
		} catch (err) {
			if (own.signal.aborted) return undefined
			throw err
		} finally {
			if (current === own) current = null
		}
	}

	onBeforeUnmount(() => current?.abort())

	return { run, busy: () => current !== null }
}
