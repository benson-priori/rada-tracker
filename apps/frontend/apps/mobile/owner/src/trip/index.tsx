import { Text } from "react-native";

import type { RootScreenProps } from "../navigation/routes";

export function TripScreen({ route }: RootScreenProps<"Trip">) {
  return <Text>{route.params.tripId}</Text>;
}
