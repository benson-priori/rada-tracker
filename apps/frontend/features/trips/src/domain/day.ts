import type { DayFigures, MpesaFigure, TripTrack } from "@rada/contracts";
import { formatDistance, formatMoney } from "@rada/format";

export const NO_TRIP_DATA = "No trip data yet";

/** A day's trip figures as the owner reads them. A figure Rada does not have reads as such, never as 0. */
export interface DayLines {
  trips: string;
  kmDriven: string;
  averageTrip: string;
  mpesa: string | null;
  perTrip: string | null;
}

/** M-Pesa the member may not see is left out; a vehicle with no till or paybill says so rather than KSh 0. */
export function mpesaLine(figure: MpesaFigure): string | null {
  switch (figure.state) {
    case "received":
      return formatMoney(figure.received_cents);
    case "not_linked":
      return "M-Pesa not linked";
    case "hidden":
      return null;
  }
}

export function perTripLine(figure: MpesaFigure): string | null {
  switch (figure.state) {
    case "received":
      return figure.per_trip_cents === null ? NO_TRIP_DATA : formatMoney(figure.per_trip_cents);
    case "not_linked":
      return "Not linked";
    case "hidden":
      return null;
  }
}

export function dayLines(day: DayFigures): DayLines {
  return {
    trips: String(day.trips_done),
    kmDriven: (day.km_m / 1000).toFixed(1),
    averageTrip:
      day.average_trip_s === null ? NO_TRIP_DATA : `${Math.round(day.average_trip_s / 60)} min`,
    mpesa: mpesaLine(day.mpesa),
    perTrip: perTripLine(day.mpesa),
  };
}

const SHORTEST_SHOWN_M = 50;

/** What a vehicle drove in the day, on a trip or not; null when it would read as 0.0 km. */
export function drivenLine(day: DayFigures): string | null {
  return day.km_m < SHORTEST_SHOWN_M ? null : formatDistance(day.km_m);
}

const COMPLETENESS: Record<TripTrack["completeness"], string> = {
  live: "In progress",
  completed: "Completed",
  partial: "Partial",
};

/** The bus's own cleaned track; an empty one is said, never filled in with a routed line. */
export function trackView(track: TripTrack) {
  return {
    line: track.points,
    start: track.start,
    end: track.end,
    completeness: COMPLETENESS[track.completeness],
    note: track.points.length ? null : NO_TRIP_DATA,
  };
}
