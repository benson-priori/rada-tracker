export interface RouteNormBand {
  band_start_hour: number;
  band_end_hour: number;
  trips: number;
  duration_p50_s: number;
  distance_p50_m: number;
}

export interface UsualTripLine {
  band: string;
  usual: string;
  basis: string;
}

const hour = (h: number): string => `${String(h).padStart(2, "0")}:00`;

function minutes(seconds: number): string {
  const total = Math.round(seconds / 60);
  if (total < 60) {
    return `${total} min`;
  }
  const rest = total % 60;

  return rest ? `${Math.floor(total / 60)} h ${rest} min` : `${total / 60} h`;
}

const km = (metres: number): string => `${(metres / 1000).toFixed(1)} km`;

export function usualTripLines(norms: readonly RouteNormBand[]): UsualTripLine[] {
  return norms.map((n) => ({
    band:
      n.band_start_hour === n.band_end_hour
        ? "All day"
        : `${hour(n.band_start_hour)}–${hour(n.band_end_hour)}`,
    usual: `${minutes(n.duration_p50_s)}, ${km(n.distance_p50_m)}`,
    basis: `from ${n.trips} trip${n.trips === 1 ? "" : "s"}`,
  }));
}
