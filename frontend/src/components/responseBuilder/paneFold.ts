// The fold control of a docked pane (DE-1). ResizablePane provides what folding its pane takes, and each pane
// puts the control in its own header row (PaneFoldButton), so nothing floats over the header's other controls.
// The value is null when the pane is not docked: a floating pane has its own Close, the rail its own Show.
import type { ComputedRef, InjectionKey } from "vue"
import type { PaneSide } from "./workspace"

export interface PaneFold {
	side: PaneSide
	/** The pane's name ("Build", "Data"): the control reads "Hide <label>". */
	label: string
	collapse: () => void
}

export const PANE_FOLD_KEY: InjectionKey<ComputedRef<PaneFold | null>> = Symbol("rb-pane-fold")
