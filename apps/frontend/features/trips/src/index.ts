export type { TripListParams, TripsGateway } from "./application/ports/gateway";
export type { FleetNoiseGateway, OfficeNoiseGateway } from "./application/ports/noise";
export type { EngineThresholdsGateway } from "./application/ports/thresholds";
export { tripCovering } from "./domain/cover";
export {
  type DayLines,
  dayLines,
  drivenLine,
  type KmSplit,
  kmSplit,
  mpesaLine,
  NO_TRIP_DATA,
  perTripLine,
  trackView,
} from "./domain/day";
export { journeyLine, partialReasons, tripEnd } from "./domain/journey";
export type { LiveTripOut, TripDetailOut, TripOut } from "./domain/models";
export type {
  KindShownOut,
  LayerOut,
  LayersOut,
  NoiseChoice,
  NoiseKind,
  NoiseRunOut,
  VisibilityOut,
} from "./domain/noise";
export { noiseChoice, noiseKindLabel, noiseRunLine, noiseShown, shownWord } from "./domain/noise";
export type { RouteNormBand, UsualTripAt, UsualTripLine } from "./domain/norms";
export { usualTripAt } from "./domain/norms";
export { tripRow } from "./domain/row";
export { proposalChange, shownZonesNote } from "./domain/rules-preview";
export type {
  ThresholdsHistoryOut,
  ThresholdsOut,
  ThresholdSpec,
  ThresholdValue,
} from "./domain/thresholds";
export {
  formatThreshold,
  shownThresholds,
  thresholdChanges,
  thresholdRefusal,
  thresholdValue,
} from "./domain/thresholds";
export { createTripsGateway } from "./infrastructure/http-gateway";
export { createFleetNoiseGateway, createOfficeNoiseGateway } from "./infrastructure/noise-gateway";
export { createEngineThresholdsGateway } from "./infrastructure/thresholds-gateway";
