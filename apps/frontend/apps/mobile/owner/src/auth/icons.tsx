import { brand } from "@rada/design-tokens";
import { StyleSheet, View } from "react-native";

const RIDGES = [1, 0.72, 0.46, 0.2];

/** The fingerprint mark, nested ridges drawn the way the tab and badge icons are drawn, because the brand kit holds
 *  no image for it. */
export function FingerprintIcon({
  color = brand.navy,
  size = 24,
}: {
  color?: string;
  size?: number;
}) {
  const stroke = Math.max(1.8, size * 0.055);
  const height = size * 0.82;

  return (
    <View style={[styles.print, { width: size, height }]}>
      {RIDGES.map((scale) => (
        <View
          key={scale}
          style={[
            styles.ridge,
            {
              width: size * scale,
              height: height * scale,
              borderTopLeftRadius: (size * scale) / 2,
              borderTopRightRadius: (size * scale) / 2,
              borderColor: color,
              borderWidth: stroke,
            },
          ]}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  print: {
    alignItems: "center",
    justifyContent: "flex-end",
  },
  ridge: {
    position: "absolute",
    bottom: 0,
    borderBottomWidth: 0,
  },
});
