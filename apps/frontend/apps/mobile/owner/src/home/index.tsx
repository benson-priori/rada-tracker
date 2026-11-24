import { NativeButton } from "@rada/ui-native";
import { View } from "react-native";

import type { TabScreenProps } from "../navigation/routes";

export function HomeScreen({ navigation }: TabScreenProps<"Home">) {
  return (
    <View>
      <NativeButton label="Fleet" onPress={() => navigation.navigate("Fleet")} />
    </View>
  );
}
