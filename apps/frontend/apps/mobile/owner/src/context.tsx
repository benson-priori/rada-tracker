import type { NativeSession } from "@rada/native-runtime";
import { createContext, useContext } from "react";

export const OwnerContext = createContext<NativeSession | null>(null);

export function useOwnerSession(): NativeSession {
  const value = useContext(OwnerContext);
  if (!value) {
    throw new Error("Owner session is missing");
  }

  return value;
}
