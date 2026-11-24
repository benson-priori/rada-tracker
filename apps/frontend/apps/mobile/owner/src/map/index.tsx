import { Text } from "react-native";

import type { RootScreenProps } from "../navigation/routes";

export function FullMapScreen({ route }: RootScreenProps<"FullMap">) {
  return <Text>{route.params?.vehicleId ?? ""}</Text>;
}
