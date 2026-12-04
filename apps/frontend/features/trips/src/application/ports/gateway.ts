import type {
  DaySummary,
  ListParams,
  LiveTripsOut,
  Page,
  RouteNormsOut,
  RulesPreviewDayTripsOut,
  RulesPreviewSummaryOut,
  TripDetailOut,
  TripOut,
  TripTrack,
} from "@rada/contracts";

export interface TripListParams extends ListParams {
  vehicleId?: string;
}

export interface TripsGateway {
  list(day: string, params?: TripListParams, signal?: AbortSignal): Promise<Page<TripOut>>;
  get(tripId: string, signal?: AbortSignal): Promise<TripDetailOut>;
  track(tripId: string, signal?: AbortSignal): Promise<TripTrack>;
  daySummary(day: string, vehicleId?: string, signal?: AbortSignal): Promise<DaySummary>;
  live(signal?: AbortSignal): Promise<LiveTripsOut>;
  routeNorms(routeKey: string, signal?: AbortSignal): Promise<RouteNormsOut>;
  rulesPreview(signal?: AbortSignal): Promise<RulesPreviewSummaryOut>;
  rulesPreviewDay(
    vehicleId: string,
    day: string,
    signal?: AbortSignal,
  ): Promise<RulesPreviewDayTripsOut>;
}
