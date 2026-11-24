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

export interface UsualTripAt {
  /** The band that holds the trip's departure hour, or null when that band has too few trips to be shown yet. */
  current: UsualTripLine | null;
  others: UsualTripLine[];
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

function line(n: RouteNormBand): UsualTripLine {
  return {
    band:
      n.band_start_hour === n.band_end_hour
        ? "All day"
        : `${hour(n.band_start_hour)}–${hour(n.band_end_hour)}`,
    usual: `${minutes(n.duration_p50_s)}, ${km(n.distance_p50_m)}`,
    basis: `from ${n.trips} trip${n.trips === 1 ? "" : "s"}`,
  };
}

const nairobiHour = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Africa/Nairobi",
  hour: "2-digit",
  hourCycle: "h23",
});

/** A band runs from its start hour up to its end hour, Nairobi time; one that ends before it starts crosses midnight. */
function holds(n: RouteNormBand, h: number): boolean {
  const { band_start_hour: start, band_end_hour: end } = n;
  if (start === end) {
    return true;
  }

  return start < end ? h >= start && h < end : h >= start || h < end;
}

/** The usual trip for the time of day the trip departed, apart from the other times of day the route has enough trips for. */
export function usualTripAt(norms: readonly RouteNormBand[], departed: string): UsualTripAt {
  const h = Number(nairobiHour.format(new Date(departed)));
  const current = norms.find((n) => holds(n, h));

  return {
    current: current ? line(current) : null,
    others: norms.filter((n) => n !== current).map(line),
  };
}
