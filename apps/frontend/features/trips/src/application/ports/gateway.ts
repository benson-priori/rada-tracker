import type {
  ListParams,
  LiveTripsOut,
  Page,
  RouteNormsOut,
  TripDetailOut,
  TripOut,
} from "@rada/contracts";

export interface TripListParams extends ListParams {
  vehicleId?: string;
}

export interface TripsGateway {
  list(day: string, params?: TripListParams, signal?: AbortSignal): Promise<Page<TripOut>>;
  get(tripId: string, signal?: AbortSignal): Promise<TripDetailOut>;
  live(signal?: AbortSignal): Promise<LiveTripsOut>;
  routeNorms(routeKey: string, signal?: AbortSignal): Promise<RouteNormsOut>;
}
