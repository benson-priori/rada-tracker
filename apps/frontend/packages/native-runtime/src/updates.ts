import * as Updates from "expo-updates";
import { useCallback, useEffect } from "react";

import { useReturnFromBackground } from "./query";
import { restartHolds } from "./restart-holds";
import { type RestartOutcome, type RunningBundle, UpdateFlow } from "./update-flow";

const flow = new UpdateFlow({
  enabled: Updates.isEnabled && !__DEV__,
  check: async () => {
    const found = await Updates.checkForUpdateAsync();

    return found.isAvailable || found.isRollBackToEmbedded;
  },
  download: async () => {
    await Updates.fetchUpdateAsync();
  },
  restart: () => Updates.reloadAsync(),
  held: () => restartHolds.held,
  settle: () => restartHolds.settle(),
  now: Date.now,
});

/** Keeps an app that is left open for days looking for updates, each time the person comes back to it. */
export function useUpdateLook(): void {
  useReturnFromBackground(useCallback(() => void flow.look(), []));
}

export interface AppUpdate {
  /** An update is on this phone and is used at the next start. */
  ready: boolean;
  restart: () => Promise<RestartOutcome>;
}

const restart = () => flow.restart();

export function useAppUpdate(): AppUpdate {
  const { isUpdatePending } = Updates.useUpdates();

  return { ready: isUpdatePending, restart };
}

/** Holds off a restart while `active`: for a screen with typed answers or a piece of work a restart would lose. */
export function useRestartHold(active = true): void {
  useEffect(() => (active ? restartHolds.take() : undefined), [active]);
}

export function runningBundle(): RunningBundle {
  return { fromStore: Updates.isEmbeddedLaunch, id: Updates.updateId, madeAt: Updates.createdAt };
}
