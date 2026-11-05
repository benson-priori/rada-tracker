/**
 * Noise runs: movements that are not trips (a stage loop, a garage, car wash or fuel visit). They are never in a
 * trip count, in pay or in a report total; a fleet only chooses whether to see them listed.
 *
 * Two gateways, because two audiences write different layers. The fleet's own gateway sets the fleet's choice and
 * reads its runs; the office's sets the platform default and a value per fleet, and reads all three layers.
 */
import type { LayersOut, NoiseKind, NoiseRunsOut, VisibilityOut } from "../../domain/noise";

export interface FleetNoiseGateway {
  /** Every kind with what this fleet shows now, and the fleet's own choice, null while it follows the office. */
  visibility(signal?: AbortSignal): Promise<VisibilityOut>;
  /** Shows or hides one kind for this fleet; null clears the fleet's choice and follows the office again. */
  setVisibility(kind: NoiseKind, shown: boolean | null): Promise<VisibilityOut>;
  /** One vehicle's runs inside an operating day, newest first, of the shown kinds only. */
  runs(vehicleId: string, day: string, signal?: AbortSignal): Promise<NoiseRunsOut>;
}

export interface OfficeNoiseGateway {
  /** The platform default per kind, which every fleet that has set nothing follows. */
  platform(signal?: AbortSignal): Promise<LayersOut>;
  setPlatform(kind: NoiseKind, shown: boolean): Promise<LayersOut>;
  /** One fleet across the platform, fleet and owner layers, and what is in force. */
  fleet(tenantId: string, signal?: AbortSignal): Promise<LayersOut>;
  setFleet(tenantId: string, kind: NoiseKind, shown: boolean | null): Promise<LayersOut>;
}
