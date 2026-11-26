import { filterLabel, type FleetFilter } from "@rada/fleet";

/** What an empty Fleet list says: the search that matched nothing, the status nobody is in, or no vehicles at all. */
export function fleetEmptyText(filter: FleetFilter, query: string, total: number): string {
  if (!total) {
    return "No vehicles in your fleet yet.";
  }
  if (query.trim()) {
    return `No vehicles match “${query.trim()}”.`;
  }

  return `No vehicles show “${filterLabel(filter)}” right now.`;
}
