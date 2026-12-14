import { brand } from "@rada/design-tokens";
import { ChevronRight, Download, type LucideIcon, RefreshCw } from "lucide-react-native";
import { type PropsWithChildren, useEffect, useRef } from "react";
import { Animated, Pressable, StyleSheet, Text, View } from "react-native";

export function NativeButton({
  label,
  onPress,
  disabled = false,
}: {
  label: string;
  onPress: () => void;
  disabled?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{
        disabled,
      }}
      disabled={disabled}
      onPress={onPress}
      style={[styles.button, disabled && styles.disabled]}
    >
      <Text style={styles.buttonLabel}>{label}</Text>
    </Pressable>
  );
}

export function NativeCard({ children }: PropsWithChildren) {
  return <View style={styles.card}>{children}</View>;
}

export function NativeLabel({ children }: PropsWithChildren) {
  return <Text style={styles.label}>{children}</Text>;
}

export function NativeSectionHeader({ title, badge }: { title: string; badge?: string }) {
  return (
    <View style={styles.sectionHeader}>
      <Text style={styles.sectionTitle}>{title.toUpperCase()}</Text>
      {badge ? <Text style={styles.sectionBadge}>{badge}</Text> : null}
    </View>
  );
}

export function RefreshIcon({ color = brand.navy, size = 16 }: { color?: string; size?: number }) {
  return <RefreshCw color={color} size={size} strokeWidth={2.2} />;
}

export function DownloadIcon({ color = brand.navy, size = 16 }: { color?: string; size?: number }) {
  return <Download color={color} size={size} strokeWidth={2.2} />;
}

export function ChevronIcon({ color = brand.muted, size = 16 }: { color?: string; size?: number }) {
  return <ChevronRight color={color} size={size} strokeWidth={2.2} />;
}

export function NativeActionRow({
  icon: Icon,
  title,
  subtitle,
  onPress,
  disabled = false,
  tone = "default",
  showChevron = true,
}: {
  icon: LucideIcon;
  title: string;
  subtitle?: string;
  onPress: () => void;
  disabled?: boolean;
  tone?: "default" | "danger";
  showChevron?: boolean;
}) {
  const danger = tone === "danger";

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      style={[styles.actionRow, disabled && styles.disabled]}
    >
      <View
        style={[
          styles.actionCircle,
          danger ? styles.actionCircleDanger : styles.actionCircleDefault,
        ]}
      >
        <Icon color={danger ? brand.danger : brand.navy} size={16} strokeWidth={2.3} />
      </View>
      <View style={styles.actionBody}>
        <Text style={[styles.actionTitle, { color: danger ? brand.danger : brand.navy }]}>
          {title}
        </Text>
        {subtitle ? (
          <Text style={styles.actionSub} numberOfLines={1}>
            {subtitle}
          </Text>
        ) : null}
      </View>
      {showChevron ? <ChevronIcon color={brand.muted} /> : null}
    </Pressable>
  );
}

export function NativeToggle({
  value,
  onValueChange,
  disabled = false,
  accessibilityLabel,
}: {
  value: boolean;
  onValueChange: (next: boolean) => void;
  disabled?: boolean;
  accessibilityLabel: string;
}) {
  const anim = useRef(new Animated.Value(value ? 1 : 0)).current;
  useEffect(() => {
    Animated.timing(anim, {
      toValue: value ? 1 : 0,
      duration: 180,
      useNativeDriver: true,
    }).start();
  }, [anim, value]);
  const translateX = anim.interpolate({
    inputRange: [0, 1],
    outputRange: [0, 20],
  });

  return (
    <Pressable
      accessibilityRole="switch"
      accessibilityLabel={accessibilityLabel}
      accessibilityState={{ checked: value, disabled }}
      disabled={disabled}
      hitSlop={8}
      onPress={() => onValueChange(!value)}
      style={[
        styles.toggleTrack,
        value ? styles.toggleTrackOn : styles.toggleTrackOff,
        disabled && styles.disabled,
      ]}
    >
      <Animated.View style={[styles.toggleThumb, { transform: [{ translateX }] }]} />
    </Pressable>
  );
}
const styles = StyleSheet.create({
  button: {
    minHeight: 44,
    borderRadius: 22,
    backgroundColor: brand.orange,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 16,
  },
  buttonLabel: {
    color: brand.navy,
    fontSize: 14,
    fontWeight: "700",
  },
  disabled: {
    opacity: 0.5,
  },
  card: {
    backgroundColor: brand.paper,
    borderColor: brand.line,
    borderRadius: 14,
    borderWidth: 1,
    padding: 12,
    gap: 6,
  },
  label: {
    color: brand.muted,
    fontSize: 11,
    fontWeight: "600",
    letterSpacing: 0.3,
    textTransform: "uppercase",
  },
  sectionHeader: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingHorizontal: 4,
    marginTop: 4,
  },
  sectionTitle: {
    color: brand.muted,
    fontSize: 11,
    fontWeight: "700",
    letterSpacing: 0.6,
  },
  sectionBadge: {
    color: brand.muted,
    fontSize: 11,
    fontWeight: "600",
  },
  actionRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    paddingVertical: 4,
  },
  actionCircle: {
    width: 34,
    height: 34,
    borderRadius: 17,
    alignItems: "center",
    justifyContent: "center",
  },
  actionCircleDefault: {
    backgroundColor: brand.navySoft,
  },
  actionCircleDanger: {
    backgroundColor: brand.dangerSoft,
  },
  actionBody: {
    flex: 1,
    gap: 2,
  },
  actionTitle: {
    fontSize: 14,
    fontWeight: "700",
  },
  actionSub: {
    color: brand.muted,
    fontSize: 12,
  },
  toggleTrack: {
    width: 48,
    height: 28,
    borderRadius: 14,
    padding: 2,
    justifyContent: "center",
  },
  toggleTrackOn: {
    backgroundColor: brand.navy,
  },
  toggleTrackOff: {
    backgroundColor: "#CBD5E1",
  },
  toggleThumb: {
    width: 24,
    height: 24,
    borderRadius: 12,
    backgroundColor: brand.paper,
    shadowColor: "#000",
    shadowOffset: { width: 0, height: 1 },
    shadowOpacity: 0.18,
    shadowRadius: 2,
    elevation: 2,
  },
});
