import type { ListParams, Page, TripsTrip } from "@rada/contracts";

export interface TripsGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<TripsTrip>>;
}
