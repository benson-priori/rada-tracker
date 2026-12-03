import type { NoiseRunOut, VisibilityOut } from "@rada/contracts";

export type {
  KindShownOut,
  LayerOut,
  LayersOut,
  NoiseRunOut,
  NoiseRunsOut,
  VisibilityOut,
} from "@rada/contracts";

export type NoiseKind = VisibilityOut["items"][number]["kind"];

const LABELS: Record<NoiseKind, string> = {
  loop: "Stage loops",
  garage: "Garage",
  car_wash: "Car wash",
  fuel: "Fuel",
  positioning: "Yard move",
};

export const noiseKindLabel = (kind: NoiseKind): string => LABELS[kind];

/** What a form control holds for a layer: following the layer above, or a choice of its own. */
export type NoiseChoice = "follow" | "show" | "hide";

export const noiseChoice = (shown: boolean | null): NoiseChoice =>
  shown === null ? "follow" : shown ? "show" : "hide";

export const noiseShown = (choice: NoiseChoice): boolean | null =>
  choice === "follow" ? null : choice === "show";

export const shownWord = (shown: boolean): string => (shown ? "Shown" : "Hidden");

/** "Car wash, 40 min" or "Stage loops: 3, 25 min"; a run that has not come back has no length yet. */
export function noiseRunLine(run: NoiseRunOut): string {
  const label = run.kind === "loop" ? `${LABELS.loop}: ${run.loops}` : LABELS[run.kind];
  if (run.ended_at === null) {
    return label;
  }
  const minutes = Math.round((Date.parse(run.ended_at) - Date.parse(run.started_at)) / 60_000);

  return `${label}, ${minutes} min`;
}
