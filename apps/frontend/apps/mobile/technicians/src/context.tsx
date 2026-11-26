import type { InstallJob } from "@rada/install";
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

import type { NavigatorScreenParams } from "@react-navigation/native";

export type TechnicianTabParams = {
  Jobs: undefined;
  Account: undefined;
};

export type JobRoutes = {
  Tabs: NavigatorScreenParams<TechnicianTabParams> | undefined;
  Job: {
    job: InstallJob;
  };
};
