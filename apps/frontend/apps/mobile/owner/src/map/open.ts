import { type NavigationProp, useNavigation } from "@react-navigation/native";
import { useCallback } from "react";

import type { Target, TrackingRoutes } from "./routes";

/** Opens a tracking route; a tab screen reaches the stack routes through its parent navigator. */
export function useOpen(): (target: Target) => void {
  const navigation = useNavigation<NavigationProp<TrackingRoutes>>();

  return useCallback(
    (target: Target) => {
      const navigate = navigation.navigate as (screen: string, params?: object) => void;
      navigate(target.screen, target.params);
    },
    [navigation],
  );
}
