import { brand, brandFonts } from "@rada/design-tokens";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { BUS_COLORS, BUS_LOOKS, type BusStyle } from "../map/bus-looks";
import { look as parts } from "../map/parts";

/** How this bus is drawn on this phone's maps: as a bus, an arrow or a dot, in its status colour or one picked here. */
export function BusLookPicker({
  style,
  statusColor,
  onChoose,
}: {
  style: BusStyle;
  statusColor: string;
  onChoose: (style: BusStyle) => void;
}) {
  const swatches = [
    { color: null, label: "Status", shown: statusColor },
    ...BUS_COLORS.map((item) => ({ ...item, shown: item.color })),
  ];

  return (
    <View style={styles.picker}>
      <View style={styles.row} accessibilityRole="radiogroup" accessibilityLabel="Marker">
        {BUS_LOOKS.map((item) => {
          const chosen = item.look === style.look;

          return (
            <Pressable
              key={item.look}
              accessibilityRole="radio"
              accessibilityState={{ checked: chosen }}
              onPress={() => onChoose({ ...style, look: item.look })}
              style={[styles.chip, chosen && styles.chipChosen]}
            >
              <Text style={[styles.chipText, chosen && styles.chipTextChosen]}>{item.label}</Text>
            </Pressable>
          );
        })}
      </View>
      <View style={styles.row} accessibilityRole="radiogroup" accessibilityLabel="Colour">
        {swatches.map((item) => {
          const chosen = item.color === style.color;

          return (
            <Pressable
              key={item.label}
              accessibilityRole="radio"
              accessibilityLabel={item.label}
              accessibilityState={{ checked: chosen }}
              onPress={() => onChoose({ ...style, color: item.color })}
              hitSlop={4}
              style={[styles.swatch, chosen && styles.swatchChosen]}
            >
              <View style={[styles.swatchFill, { backgroundColor: item.shown }]} />
            </Pressable>
          );
        })}
      </View>
      <Text style={parts.text}>
        Saved on this phone only. &quot;Status&quot; colours the bus by moving, stopped or offline.
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  picker: {
    gap: 12,
  },
  row: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: 8,
  },
  chip: {
    paddingHorizontal: 14,
    paddingVertical: 8,
    borderRadius: 18,
    borderWidth: 1,
    borderColor: "rgba(3, 14, 84, 0.2)",
  },
  chipChosen: {
    backgroundColor: brand.navy,
    borderColor: brand.navy,
  },
  chipText: {
    color: brand.navy,
    fontFamily: brandFonts.heading,
    fontSize: 14,
  },
  chipTextChosen: {
    color: brand.paper,
  },
  swatch: {
    width: 36,
    height: 36,
    borderRadius: 18,
    padding: 3,
    borderWidth: 2,
    borderColor: "transparent",
  },
  swatchChosen: {
    borderColor: brand.navy,
  },
  swatchFill: {
    flex: 1,
    borderRadius: 15,
  },
});
