/**
 * The four answers the Apps & Actions browser loads, as the lab backend gave them on 2026-11-13
 * (catalogSources.json): 32 node types in 10 apps, 111 Velociraptor artifacts (75 Windows, 24 Linux,
 * 12 MacOS) from the analyst allowlist while Velociraptor was unreachable, 44 CoPilot Actions
 * (26 Windows, 18 Linux) and the library's 17 starter templates and 1 saved playbook.
 */
import type { CatalogSources, SourceState } from "../../catalog"
import type {
	ArtifactCatalogResponse,
	CopilotActionCatalogResponse,
	PlaybookLibraryResponse,
	PlaybookNodeTypesResponse
} from "@/types/playbooks.d"
import raw from "./catalogSources.json"

function clone<T>(v: T): T {
	return JSON.parse(JSON.stringify(v)) as T
}

export function nodeTypesData(): PlaybookNodeTypesResponse {
	return clone(raw.nodeTypes) as unknown as PlaybookNodeTypesResponse
}
export function artifactsData(): ArtifactCatalogResponse {
	return clone(raw.artifacts) as unknown as ArtifactCatalogResponse
}
export function actionsData(): CopilotActionCatalogResponse {
	return clone(raw.actions) as unknown as CopilotActionCatalogResponse
}
export function libraryData(): PlaybookLibraryResponse {
	return clone(raw.library) as unknown as PlaybookLibraryResponse
}

export function loaded<T>(data: T | null): SourceState<T> {
	return { data, loading: false, error: null }
}

/** Every source loaded, with optional replacements. */
export function fixtureSources(over: Partial<CatalogSources> = {}): CatalogSources {
	return {
		nodeTypes: loaded(nodeTypesData()),
		artifacts: loaded(artifactsData()),
		actions: loaded(actionsData()),
		library: loaded(libraryData()),
		...over
	}
}

/** U+200B ZERO WIDTH SPACE, built from its code point so no editor hides it. */
export const ZWSP = String.fromCharCode(0x200B)
