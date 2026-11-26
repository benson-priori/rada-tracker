import { type ApiTransport } from "@rada/api-client";
import { useCallback, useMemo } from "react";

import {
  createAccountDeletion,
  createDemoAccountDeletion,
  requestAfterStepUp,
} from "./deletion-client";

export * from "./deletion-client";

export interface DeletionSession {
  http: ApiTransport;
  demo: boolean;
  stepUp: () => Promise<void>;
  logout: () => Promise<void>;
}

export function useAccountDeletion({ http, demo, stepUp, logout }: DeletionSession) {
  const deletion = useMemo(
    () => (demo ? createDemoAccountDeletion() : createAccountDeletion(http)),
    [demo, http],
  );
  const load = useCallback(() => deletion.current(), [deletion]);
  const request = useCallback(() => requestAfterStepUp(stepUp, deletion), [deletion, stepUp]);
  const onRequested = useCallback(() => void logout(), [logout]);

  return { load, request, onRequested };
}
