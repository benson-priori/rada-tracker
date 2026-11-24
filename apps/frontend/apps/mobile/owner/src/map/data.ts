import { createAlertsGateway } from "@rada/alerts";
import { isOperationAvailable } from "@rada/contracts";
import { createLiveFleetGateway } from "@rada/fleet";
import { operatingDay } from "@rada/format";
import { useNativeQuery } from "@rada/native-runtime";
import { createTripsGateway } from "@rada/trips";
import { useCallback, useMemo } from "react";

import { useOwnerSession } from "../context";
import { canOpenMoney } from "./routes";

export function useTrackingServices() {
  const { http } = useOwnerSession();

  return useMemo(
    () => ({
      live: createLiveFleetGateway(http),
      trips: createTripsGateway(http),
      alerts: createAlertsGateway(http),
    }),
    [http],
  );
}

/**
 * Reads one API operation, or nothing while the API does not offer it yet: `data` stays null and `missing` is set,
 * so the screen says the figure is not available instead of showing a stand-in.
 */
export function useOperationQuery<T>(key: string, load: (signal: AbortSignal) => Promise<T>) {
  const { demo } = useOwnerSession();
  const offered = demo || isOperationAvailable(key);
  const query = useNativeQuery(
    useCallback(
      (signal: AbortSignal) => (offered ? load(signal) : Promise.resolve(null)),
      [offered, load],
    ),
  );

  return { ...query, missing: !offered };
}

export function useCanOpenMoney(): boolean {
  const { actor, demo } = useOwnerSession();

  return canOpenMoney(actor?.permissions ?? [], isOperationAvailable("hesabu"), demo);
}

/** The operating day the phone is in now; read where a screen loads, so the domain code never reads the clock. */
export const today = (): string => operatingDay(new Date());
