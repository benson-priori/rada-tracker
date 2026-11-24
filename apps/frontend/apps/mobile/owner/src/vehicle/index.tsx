import { Text } from "react-native";

import type { RootScreenProps } from "../navigation/routes";

export function VehicleScreen({ route }: RootScreenProps<"Vehicle">) {
  return <Text>{route.params.vehicleId}</Text>;
}
