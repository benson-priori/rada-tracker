export interface UiEvent {
  name: "page_load" | "api_failure" | "auth_failure";
  area: "owner" | "office" | "technician";
  status?: number;
  duration_ms?: number;
}

export type EventSink = (event: Readonly<UiEvent>) => void;

/** Composition supplies an approved sink; raw URLs, bodies and identities are never accepted. */
export function createUiRecorder(sink: EventSink) {
  return (event: UiEvent): void => {
    if (
      !["page_load", "api_failure", "auth_failure"].includes(event.name) ||
      !["owner", "office", "technician"].includes(event.area)
    ) {
      return;
    }
    const safe: UiEvent = {
      name: event.name,
      area: event.area,
    };
    if (
      Number.isInteger(event.status) &&
      event.status !== undefined &&
      event.status >= 100 &&
      event.status <= 599
    ) {
      safe.status = event.status;
    }
    if (
      event.duration_ms !== undefined &&
      Number.isFinite(event.duration_ms) &&
      event.duration_ms >= 0 &&
      event.duration_ms <= 120_000
    ) {
      safe.duration_ms = event.duration_ms;
    }
    try {
      sink(Object.freeze(safe));
    } catch {
      /* Observability cannot interrupt a business interaction. */
    }
  };
}
