import type { BusLook } from "@rada/ui-native/map";

/** How one bus is drawn on this phone's maps. With no colour of its own it takes the colour of its status. */
export interface BusStyle {
  look: BusLook;
  color: string | null;
}

export type BusStyles = Readonly<Record<string, BusStyle>>;

export const DEFAULT_BUS_STYLE: BusStyle = { look: "bus", color: null };

export const BUS_LOOKS: readonly { look: BusLook; label: string }[] = [
  { look: "bus", label: "Bus" },
  { look: "arrow", label: "Arrow" },
  { look: "dot", label: "Dot" },
];

export const BUS_COLORS: readonly { color: string; label: string }[] = [
  { color: "#1a73e8", label: "Blue" },
  { color: "#d93025", label: "Red" },
  { color: "#f29900", label: "Orange" },
  { color: "#fbbc04", label: "Yellow" },
  { color: "#188038", label: "Green" },
  { color: "#8430ce", label: "Purple" },
  { color: "#3c4043", label: "Charcoal" },
];

const MOST_BUSES = 500;
const looks = new Set<string>(BUS_LOOKS.map((item) => item.look));
const colors = new Set<string>(BUS_COLORS.map((item) => item.color));

function readStyle(value: unknown): BusStyle | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const { look, color } = value as Record<string, unknown>;
  if (typeof look !== "string" || !looks.has(look)) {
    return null;
  }
  if (color !== null && (typeof color !== "string" || !colors.has(color))) {
    return null;
  }

  return { look: look as BusLook, color };
}

/** The looks kept on this phone. Anything that is not one of the offered looks and colours is left out. */
export function readBusStyles(raw: string | null): BusStyles {
  let parsed: unknown;
  try {
    parsed = raw ? JSON.parse(raw) : null;
  } catch {
    return {};
  }
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return {};
  }

  return Object.fromEntries(
    Object.entries(parsed)
      .slice(0, MOST_BUSES)
      .flatMap(([vehicleId, value]) => {
        const style = readStyle(value);

        return style ? [[vehicleId, style] as const] : [];
      }),
  );
}

export function busStyleFor(styles: BusStyles, vehicleId: string): BusStyle {
  return styles[vehicleId] ?? DEFAULT_BUS_STYLE;
}

/** The looks with one bus changed. A bus put back to the plain look is dropped, so only real choices are kept. */
export function withBusStyle(styles: BusStyles, vehicleId: string, style: BusStyle): BusStyles {
  const rest = Object.fromEntries(Object.entries(styles).filter(([id]) => id !== vehicleId));
  const plain = style.look === DEFAULT_BUS_STYLE.look && style.color === DEFAULT_BUS_STYLE.color;

  return plain ? rest : { ...rest, [vehicleId]: style };
}
