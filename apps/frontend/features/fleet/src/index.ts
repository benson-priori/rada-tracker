export type { FleetGateway } from "./application/ports/gateway";
export type {
  StaffVehicleCommands,
  StaffVehiclesGateway,
} from "./application/ports/staff-vehicles";
export type {
  StageNamesGateway,
  StagePage,
  StageSuggestionsGateway,
  SuggestionPage,
} from "./application/ports/stage-names";
export {
  type DayFigures,
  filterLabel,
  FLEET_FILTERS,
  FLEET_SORTS,
  FLEET_STATUSES,
  type FleetFilter,
  type FleetSort,
  type FleetView,
  fleetView,
  headingLine,
  matchesPlate,
  offMapLine,
  parseFleetFilter,
  type Placed,
  sortFleet,
  sortLabel,
  splitByMap,
  statusLabel,
  unknownReason,
  whereLine,
} from "./domain/live";
export type { VehicleOut } from "./domain/models";
export { REASSIGN_REASON_MAX, reassignConsequence, reassignReasonGiven } from "./domain/reassign";
export {
  aliasesFrom,
  aliasesProblem,
  candidateLine,
  nameProblem,
  radiusProblem,
  readStageForm,
  STAGE_ALIASES_MAX,
  STAGE_NAME_MAX,
  STAGE_NOTE_MAX,
  STAGE_RADIUS_MAX,
  STAGE_RADIUS_MIN,
  stageChangeLabel,
  type StageForm,
  stageRefusal,
  stageSourceLabel,
  type StageStatus,
  type StageValues,
  SUGGESTION_STATUSES,
  type SuggestionStatus,
  suggestionStatusLabel,
} from "./domain/stage-names";
export { createFleetGateway } from "./infrastructure/http-gateway";
export { createLiveFleetGateway, type LiveFleetGateway } from "./infrastructure/live";
export { createFleetPositionsGateway } from "./infrastructure/positions";
export {
  createStaffVehicleCommands,
  createStaffVehiclesGateway,
} from "./infrastructure/staff-vehicles";
export { createStageNames, createStageSuggestions } from "./infrastructure/stage-names";
export { createVehicleEditor, type VehicleEditor } from "./infrastructure/vehicles";
export { createZoneEditor, type ZoneEditor } from "./infrastructure/zones";
