import { ApiError } from "@rada/api-client";
import type { AreaIn } from "@rada/contracts";
import type { ZoneEditor } from "@rada/fleet";
import type { NativeSession } from "@rada/native-runtime";

import {
  alsoCalled,
  type Area,
  type NamedPlace,
  OTHER_NAMES_MAX,
  placeCalled,
  type PlaceNames,
  renamedTo,
  savedLine,
} from "./area";

/** What to do at a pin that is inside a place already named. */
export type KnownPlaceChoice = "rename" | "also" | "new";

export type PlaceChange =
  { kind: "area"; input: AreaIn } | { kind: "names"; zoneId: string; names: PlaceNames };

export interface PlaceForm {
  name: string;
  area: Area | null;
  /** Whether vehicles sleep there; null when the person does not know, undefined until they answer. */
  overnight: boolean | null | undefined;
  known: NamedPlace | null;
  choice: KnownPlaceChoice | null;
  places: readonly NamedPlace[];
}

/** What saving the form would do. With no change and no problem, the form is only unfinished. */
export interface PlacePlan {
  change: PlaceChange | null;
  problem: string | null;
  note: string | null;
}

const stopped = (problem: string | null): PlacePlan => ({ change: null, problem, note: null });

function renamePlan(known: NamedPlace, name: string, places: readonly NamedPlace[]): PlacePlan {
  if (name === known.name) {
    return stopped("That is its name already.");
  }
  const names = renamedTo(known, name, places);

  return {
    change: { kind: "names", zoneId: known.id, names },
    problem: null,
    note: placeCalled(known.name, [{ ...known, ...names }])
      ? null
      : `${known.name} will not be kept as another name, because ${
          placeCalled(known.name, places, known.id)
            ? "a different place uses it too"
            : `this place already has ${OTHER_NAMES_MAX} other names`
        }.`,
  };
}

function aliasPlan(known: NamedPlace, name: string): PlacePlan {
  const names = alsoCalled(known, name);

  return names
    ? { change: { kind: "names", zoneId: known.id, names }, problem: null, note: null }
    : stopped(
        placeCalled(name, [known])
          ? "It goes by that name already."
          : `It already has ${OTHER_NAMES_MAX} other names, which is the most it can have.`,
      );
}

export function planPlace({ name, area, overnight, known, choice, places }: PlaceForm): PlacePlan {
  const wanted = name.trim();
  if (!wanted || !area || (known && !choice)) {
    return stopped(null);
  }
  const named = known && choice !== "new" ? known : null;
  if (placeCalled(wanted, places, named?.id)) {
    return stopped(`Another place already goes by ${wanted}. Choose a different name.`);
  }
  if (named) {
    return choice === "rename" ? renamePlan(named, wanted, places) : aliasPlan(named, wanted);
  }
  if (overnight === undefined) {
    return stopped(null);
  }

  return {
    change: {
      kind: "area",
      input: {
        name: wanted,
        lat: area.lat,
        lon: area.lon,
        radius_m: area.radiusM,
        overnight,
      },
    },
    problem: null,
    note: null,
  };
}

const alsoLine = (aliases: readonly string[]) =>
  aliases.length ? ` People also call it ${aliases.join(", ")}.` : "";

export const knownPlaceLine = (place: NamedPlace): string =>
  `The pin is at ${place.name}.${alsoLine(place.aliases)}`;

/** The server wants a fresh step-up for either change, and answers with the place as every app will now show it. */
export async function savePlace(
  session: Pick<NativeSession, "stepUp">,
  zones: Pick<ZoneEditor, "nameArea" | "setNames">,
  change: PlaceChange,
): Promise<string> {
  await session.stepUp();
  if (change.kind === "area") {
    return savedLine(await zones.nameArea(change.input));
  }
  const place = await zones.setNames(change.zoneId, change.names);

  return `This place is now called ${place.name}.${alsoLine(place.aliases)}`;
}

/** A phone that ran out of time has not found itself, so it is said the same way as one that cannot. */
export const fixProblem = (error: unknown): unknown =>
  error instanceof ApiError && error.code === "request_timeout"
    ? new ApiError(400, "location_unavailable")
    : error;
