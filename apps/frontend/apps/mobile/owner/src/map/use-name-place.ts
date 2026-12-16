import { useFocusEffect } from "@react-navigation/native";
import { useCallback, useRef } from "react";

import { useCanNamePlaces } from "./data";
import { useOpen } from "./open";
import { nameAreaTarget } from "./routes";

/** Opens the naming screen and reloads the places on the way back; null for a member who may not name them. */
export function useNamePlace(reload: () => void): (() => void) | null {
  const open = useOpen();
  const canName = useCanNamePlaces();
  const went = useRef(false);

  useFocusEffect(
    useCallback(() => {
      if (!went.current) {
        return;
      }
      went.current = false;
      reload();
    }, [reload]),
  );

  const nameHere = useCallback(() => {
    went.current = true;
    open(nameAreaTarget);
  }, [open]);

  return canName ? nameHere : null;
}
