import type { InstallJob } from "@rada/contracts";
import type { NativeSession } from "@rada/native-runtime";
import { createContext, useContext } from "react";

export const TechnicianContext = createContext<NativeSession | null>(null);

export function useTechnicianSession(): NativeSession {
  const value = useContext(TechnicianContext);
  if (!value) {
    throw new Error("Technician session is missing");
  }

  return value;
}

export type JobRoutes = {
  Account: undefined;
  Jobs: undefined;
  Job: {
    job: InstallJob;
  };
};
