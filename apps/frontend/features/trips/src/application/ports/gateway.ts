import type { TripsTrip, Page, ListParams } from "@rada/contracts";
export interface TripsGateway {
  list(params?: ListParams, signal?: AbortSignal): Promise<Page<TripsTrip>>;
}
