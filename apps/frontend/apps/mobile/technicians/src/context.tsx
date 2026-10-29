import { createContext, useContext } from "react";
import type { NativeSession } from "@rada/native-runtime";
import type { InstallJob } from "@rada/contracts";
export const TechnicianContext = createContext<NativeSession | null>(null);
export function useTechnicianSession(): NativeSession {
  const value = useContext(TechnicianContext);
  if (!value) throw new Error("Technician session is missing");
  return value;
}
export type JobRoutes = {
  Jobs: undefined;
  Job: {
    job: InstallJob;
  };
};
